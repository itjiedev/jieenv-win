import json
import os
import re
import sys
import threading
import time
import shutil
import logging
import subprocess
from datetime import datetime, timezone

import requests

try:
    import winreg
except ImportError:
    winreg = None

from apps.devtools.services.git.config import (
    GIT_DIR, GIT_LATEST_CACHE_FILE, GIT_INSTALLED_FILE,
    GIT_MIRRORS, GIT_SCRAPE_URL, GIT_DEFAULT_INSTALL_DIR,
    GIT_LATEST_TTL, GIT_INSTALL_TIMEOUT, GIT_DOWNLOAD_RETRIES,
    GIT_DOWNLOAD_TIMEOUT,
)

logger = logging.getLogger(__name__)


class GitError(Exception):
    pass


class GitRegistryError(GitError):
    pass


class GitDownloadError(GitError):
    pass


_CACHE_WRITE_LOCK = threading.Lock()


def _ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _load_json(path, default=None):
    if not os.path.isfile(path):
        return default if default is not None else {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        logger.warning('读取 %s 失败: %s', path, e)
        return default if default is not None else {}


def _write_json_atomic(path, data):
    _ensure_dir(os.path.dirname(path))
    with _CACHE_WRITE_LOCK:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def _parse_iso_time(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace('Z', '+00:00'))
    except Exception:
        return None


def _mirrors_from_github_url(filename, github_url, ver_info=None):
    mirrors = []
    for m in GIT_MIRRORS:
        mirrors.append({
            'key': m['key'],
            'label': m['label'],
            'url': m['build_url'](filename, ver_info),
        })
    mirrors.append({
        'key': 'official',
        'label': '官方 GitHub',
        'url': github_url,
    })
    return mirrors


def _scrape_git_scm(timeout=15):
    headers = {'User-Agent': 'jieenv-git-installer/1.0'}
    resp = requests.get(GIT_SCRAPE_URL, headers=headers, timeout=timeout)
    resp.raise_for_status()
    html = resp.text

    version_m = re.search(r'id="auto-download-version">([^<]+)', html)
    href_m = re.search(r'id="auto-download-link"\s+href="([^"]+)', html)
    date_m = re.search(r'id="auto-download-date">([^<]+)', html)

    if not version_m or not href_m:
        raise GitError(f'无法从 {GIT_SCRAPE_URL} 提取版本信息，页面结构可能变化')

    raw_version = version_m.group(1).strip()
    github_url = href_m.group(1).strip()
    release_date = date_m.group(1).strip() if date_m else ''

    filename = github_url.rsplit('/', 1)[-1] if '/' in github_url else github_url

    product_version = raw_version.replace(' ', '')
    return {
        'productVersion': product_version,
        'filename': filename,
        'github_url': github_url,
        'release_date': release_date,
    }


def _git_latest_uncached():
    info = _scrape_git_scm()
    mirrors = _mirrors_from_github_url(info['filename'], info['github_url'], info)
    result = {
        'productVersion': info['productVersion'],
        'filename': info['filename'],
        'release_date': info['release_date'],
        'github_url': info['github_url'],
        'mirrors': mirrors,
        'fetched_at': _now_iso(),
    }
    _write_json_atomic(GIT_LATEST_CACHE_FILE, result)
    return result


def get_git_latest(refresh=False, allow_fetch=True):
    if not refresh:
        cached = _load_json(GIT_LATEST_CACHE_FILE)
        if cached:
            fetched_at = _parse_iso_time(cached.get('fetched_at'))
            if fetched_at:
                now = datetime.now(timezone.utc)
                age = (now - fetched_at).total_seconds()
                if age < GIT_LATEST_TTL:
                    return cached
            else:
                return cached

        if not allow_fetch:
            return {}

    if not allow_fetch:
        raise GitError('无法获取 Git 最新版本：无缓存且禁止联网抓取')

    return _git_latest_uncached()


def get_git_options(refresh=False):
    if refresh:
        return git_detect_installed()
    return _load_json(GIT_INSTALLED_FILE)


def git_detect_installed():
    result = {}
    try:
        import winreg
    except ImportError:
        _write_json_atomic(GIT_INSTALLED_FILE, {})
        return {}

    reg_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

    for root, base_path in reg_keys:
        try:
            with winreg.OpenKey(root, base_path) as key:
                subkey_count = winreg.QueryInfoKey(key)[0]
                for i in range(subkey_count):
                    try:
                        subkey_name = winreg.EnumKey(key, i)
                    except OSError:
                        continue
                    if "Git" not in subkey_name and "git" not in subkey_name:
                        continue
                    try:
                        with winreg.OpenKey(root, base_path + "\\" + subkey_name) as sk:
                            dn = _reg_val(sk, 'DisplayName')
                            if dn and 'Git' in dn:
                                result = {
                                    'registry_path': base_path + "\\" + subkey_name,
                                    'registry_root': _reg_root_name(root),
                                    'DisplayName': dn,
                                    'DisplayVersion': _reg_val(sk, 'DisplayVersion'),
                                    'InstallLocation': _reg_val(sk, 'InstallLocation'),
                                    'UninstallString': _reg_val(sk, 'UninstallString'),
                                    'QuietUninstallString': _reg_val(sk, 'QuietUninstallString'),
                                    'InstallDate': _reg_val(sk, 'InstallDate'),
                                    'installed_at': _now_iso(),
                                }
                                _write_json_atomic(GIT_INSTALLED_FILE, result)
                                return result
                    except OSError:
                        continue
        except OSError:
            continue

    _write_json_atomic(GIT_INSTALLED_FILE, {})
    return {}


def _reg_val(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except (FileNotFoundError, OSError):
        return ''


def _reg_root_name(root):
    import winreg
    return {
        winreg.HKEY_LOCAL_MACHINE: 'HKLM',
        winreg.HKEY_CURRENT_USER: 'HKCU',
    }.get(root, 'Unknown')


def download_git(download_urls, filename, on_progress=None):
    _ensure_dir(os.path.join(os.path.dirname(GIT_LATEST_CACHE_FILE)))
    target_dir = os.path.join(os.path.dirname(GIT_LATEST_CACHE_FILE))
    pkg_path = os.path.join(target_dir, filename)

    if os.path.exists(pkg_path) and os.path.getsize(pkg_path) > 0:
        if on_progress:
            on_progress(f'安装包已存在，跳过下载: {pkg_path}')
        return pkg_path

    last_err = None
    for idx, url in enumerate(download_urls):
        for attempt in range(1, GIT_DOWNLOAD_RETRIES + 1):
            try:
                if on_progress:
                    label = url.split('/')[2] if '/' in url else url
                    on_progress(f'[{idx + 1}/{len(download_urls)}] 尝试 {label}（第 {attempt} 次）')

                _download_with_progress(url, pkg_path, on_progress)
                if os.path.exists(pkg_path) and os.path.getsize(pkg_path) > 0:
                    if on_progress:
                        on_progress(f'下载完成: {pkg_path}')
                    return pkg_path
                else:
                    if os.path.exists(pkg_path):
                        try:
                            os.remove(pkg_path)
                        except OSError:
                            pass
                    last_err = GitDownloadError('下载完成但文件为空')
            except Exception as e:
                last_err = e
                logger.warning('下载 %s 失败 (尝试 %d): %s', url, attempt, e)
                if os.path.exists(pkg_path):
                    try:
                        os.remove(pkg_path)
                    except OSError:
                        pass
                time.sleep(1)

    raise GitDownloadError(f'所有镜像下载失败，最后错误: {last_err}')


def _download_with_progress(url, target_path, on_progress):
    headers = {'User-Agent': 'jieenv-git-installer/1.0'}
    with requests.get(url, headers=headers, stream=True, timeout=GIT_DOWNLOAD_TIMEOUT) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get('content-length', 0))
        downloaded = 0
        last_report = time.time()
        chunk_size = 8192
        _ensure_dir(os.path.dirname(target_path))
        tmp_path = target_path + '.part'
        try:
            with open(tmp_path, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=chunk_size):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    now = time.time()
                    if now - last_report >= 1.0 or not total or downloaded >= total:
                        last_report = now
                        if on_progress:
                            if total:
                                pct = int(downloaded * 100 / total)
                                mb_done = downloaded / (1024 * 1024)
                                mb_total = total / (1024 * 1024)
                                on_progress(f'下载进度: {pct}% ({mb_done:.1f}/{mb_total:.1f} MB)')
                            else:
                                on_progress(f'已下载: {downloaded / (1024 * 1024):.1f} MB')
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise
        os.replace(tmp_path, target_path)


def run_silent_install(installer_path, install_dir=None, on_progress=None):
    if not os.path.isfile(installer_path):
        raise GitError(f'安装包不存在: {installer_path}')

    if not install_dir:
        install_dir = GIT_DEFAULT_INSTALL_DIR

    installer_path = os.path.abspath(installer_path)
    install_dir = os.path.abspath(install_dir)

    if not install_dir.lower().endswith('git'):
        install_dir = os.path.join(install_dir, 'Git')

    install_dir = install_dir.rstrip(os.sep)

    _ensure_dir(os.path.dirname(install_dir))

    import tempfile
    inf_path = os.path.join(tempfile.gettempdir(), 'git_install.inf')
    inf_content = (
        f'[Setup]\n'
        f'Dir={install_dir}\n'
        f'Group=Git\n'
        f'NoIcons=0\n'
        f'SetupType=default\n'
        f'Components=icons,ext\\reg\\shellhere,assoc,assoc_sh\n'
    )
    with open(inf_path, 'w', encoding='gbk') as f:
        f.write(inf_content)

    args = [
        installer_path,
        '/SILENT',
        '/NORESTART',
        '/SP-',
        '/SUPPRESSMSGBOXES',
        '/LOADINF=' + inf_path,
        '/DIR=' + install_dir,
    ]

    if on_progress:
        on_progress(f'正在启动 Git 安装程序...')
        on_progress(f'安装目录: {install_dir}')
        on_progress(f'INF 文件路径: {inf_path}')
        on_progress(f'INF 文件内容:')
        for line in inf_content.strip().split('\n'):
            on_progress(f'  {line}')
        on_progress('正在安装，请关注安装程序进度窗口...')

    proc = subprocess.Popen(args)

    try:
        code = proc.wait(timeout=GIT_INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise GitError(f'Git 安装超时（{GIT_INSTALL_TIMEOUT} 秒）')

    if code != 0:
        raise GitError(f'Git 安装失败，退出码 {code}')

    if on_progress:
        on_progress('Git 安装程序已退出，正在刷新安装信息...')

    git_detect_installed()
    return 0


def run_silent_uninstall(install_info=None, on_progress=None):
    if install_info is None:
        install_info = git_detect_installed()

    if not install_info:
        raise GitRegistryError('未检测到已安装的 Git')

    quiet_cmd = install_info.get('QuietUninstallString') or install_info.get('UninstallString')

    if not quiet_cmd:
        raise GitRegistryError('注册表中未找到卸载命令（QuietUninstallString / UninstallString）')

    exe, args = _split_uninstall_command(quiet_cmd)

    if not exe or not os.path.exists(exe):
        raise GitRegistryError(f'卸载程序不存在: {exe or quiet_cmd}')

    if on_progress:
        on_progress(f'正在启动 Git 卸载程序...')
        on_progress('正在卸载，请关注卸载程序进度窗口...')

    cmd = f'"{exe}" {args}'.strip() if args else f'"{exe}"'

    try:
        proc = subprocess.Popen(cmd, shell=True)
        code = proc.wait(timeout=GIT_INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise GitError(f'Git 卸载超时（{GIT_INSTALL_TIMEOUT} 秒）')

    if code != 0:
        raise GitError(f'Git 卸载失败，退出码 {code}')

    if on_progress:
        on_progress('Git 卸载程序已退出，正在刷新安装信息...')

    git_detect_installed()
    return 0


def _split_uninstall_command(cmd):
    cmd = (cmd or '').strip()
    if not cmd:
        return '', ''
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        if end != -1:
            return cmd[1:end], cmd[end + 1:].strip()
        return cmd.strip('"'), ''
    idx = cmd.lower().find('.exe')
    if idx != -1:
        cut = idx + len('.exe')
        return cmd[:cut], cmd[cut:].strip()
    parts = cmd.split(None, 1)
    return parts[0], (parts[1] if len(parts) > 1 else '')


def _normalize_version(v):
    if not v:
        return ()
    s = v.strip().lstrip('vV')
    m = re.search(r'\((\d+)\)\s*$', s)
    extra = m.group(1) if m else None
    s = re.sub(r'\(\d+\)\s*$', '', s)
    parts = []
    for p in s.split('.'):
        m2 = re.match(r'(\d+)', p)
        if m2:
            parts.append(int(m2.group(1)))
    if extra:
        parts.append(int(extra))
    return tuple(parts)


def git_needs_upgrade(current_version, latest_version):
    c = _normalize_version(current_version)
    l = _normalize_version(latest_version)
    if not l:
        return False
    if not c:
        return True
    n = max(len(c), len(l))
    c = c + (0,) * (n - len(c))
    l = l + (0,) * (n - len(l))
    return c < l