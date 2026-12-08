"""
Python Installer 自动下载与安装（Windows）。

安装流程（前端阻塞式同步执行）：
1. 从官网下载 Windows Installer (exe)；
2. 执行静默安装到指定目录；
3. 将环境信息登记到 python 应用的 storage。

安装选项（options）:
    version        版本号，如 3.13.5
    msi_url        exe 安装包下载地址
    install_dir    安装目录（默认 PYTHON_INSTALL_DIR/Python<version>）
    add_to_path    是否添加到 PATH（默认 False）
    install_pip    是否安装 pip（默认 True）
"""
import os
import re
import time
import shutil
import logging
import subprocess
import urllib.request
from pathlib import Path

from django.conf import settings

from . import storage
from . import python_download
from .config import DOWNLOAD_DIR, PYTHON_INSTALL_DIR, TMP_DIR
from .python_download import DOWNLOAD_HEADERS

logger = logging.getLogger(__name__)

_CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0


class InstallError(Exception):
    """安装过程可预期错误，消息直接展示给用户"""


def _get_default_install_dir(version: str) -> str:
    """根据版本号自动生成默认安装目录（从应用配置读取基础目录）"""
    from pathlib import Path
    base_dir = Path(storage.load_config().get('install_dir') or str(PYTHON_INSTALL_DIR))
    return str(base_dir / f'Python{version}_installer')


def _find_upgrade_target_dir(version: str) -> str:
    """同 minor 系列升级时，找到旧版本的实际 install_dir。

    优先从 storage 记录里拿，后备 detect_installed 注册表探测。
    返回空串表示找不到（不应该出现，views.py 已前置校验过）。
    """
    target_minor = '.'.join(version.split('.')[:2])
    target_tuple = tuple(int(x) for x in version.split('.'))

    candidates = []

    for record in storage.list_installed():
        rec_ver = record.get('version', '')
        if '.'.join(rec_ver.split('.')[:2]) == target_minor:
            rec_tuple = tuple(int(x) for x in rec_ver.split('.'))
            if rec_tuple < target_tuple:
                candidates.append((rec_tuple, record.get('install_dir', '')))

    if not candidates:
        from .detect import detect_installed
        for ver, info in detect_installed().items():
            if '.'.join(ver.split('.')[:2]) == target_minor:
                ver_tuple = tuple(int(x) for x in ver.split('.'))
                if ver_tuple < target_tuple:
                    candidates.append((ver_tuple, str(Path(info['path']).parent)))

    if not candidates:
        return ''
    candidates.sort(key=lambda x: x[0])
    return candidates[-1][1]


def _find_exe_from_registry(version: str) -> str:
    """从注册表 PythonCore 读取指定 minor 系列的 python.exe 路径。

    升级完成后，Installer 原地覆盖旧版本目录并更新注册表；
    此时我们传入的 install_dir 可能不是实际目录（Installer 忽略 TargetDir），
    所以必须从注册表拿真实路径。
    """
    if os.name != 'nt':
        return ''
    try:
        import winreg
    except ImportError:
        return ''

    target_minor = '.'.join(version.split('.')[:2])
    hives = [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]
    subkeys = [
        r'SOFTWARE\Python\PythonCore',
        r'SOFTWARE\WOW6432Node\Python\PythonCore',
    ]
    for hive in hives:
        for sub in subkeys:
            try:
                core = winreg.OpenKey(hive, sub)
            except OSError:
                continue
            try:
                idx = 0
                while True:
                    try:
                        name = winreg.EnumKey(core, idx)
                    except OSError:
                        break
                    idx += 1
                    reg_minor = name.split('-')[0]
                    if reg_minor != target_minor:
                        continue
                    try:
                        with winreg.OpenKey(core, name + r'\InstallPath') as ip:
                            install_dir, _ = winreg.QueryValueEx(ip, '')
                        if install_dir:
                            candidate = str(Path(install_dir) / 'python.exe')
                            if Path(candidate).is_file():
                                return candidate
                    except OSError:
                        continue
            finally:
                winreg.CloseKey(core)
    return ''


def _remove_same_minor_old_versions(version: str) -> None:
    """升级完成后，清理 storage 里同 minor 系列比新版本旧的记录。

    Python Installer 同系列升级是原地覆盖，旧版本记录已失效。
    """
    target_minor = '.'.join(version.split('.')[:2])
    target_tuple = tuple(int(x) for x in version.split('.'))

    for record in list(storage.list_installed()):
        rec_ver = record.get('version', '')
        if rec_ver == version:
            continue
        if '.'.join(rec_ver.split('.')[:2]) == target_minor:
            rec_tuple = tuple(int(x) for x in rec_ver.split('.'))
            if rec_tuple < target_tuple:
                storage.remove_installed(rec_ver)


def _download_launcher(url: str, version: str, on_progress=None) -> Path:
    """下载 py launcher MSI 安装包，返回本地文件路径。"""
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f'launcher-{version}.msi'
    msi_path = DOWNLOAD_DIR / filename

    # 已下载完整则直接复用
    req = urllib.request.Request(url, headers=DOWNLOAD_HEADERS, method='HEAD')
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            total = int(resp.headers.get('Content-Length') or 0)
    except Exception:
        total = 0

    if msi_path.exists() and total and msi_path.stat().st_size >= total:
        if on_progress:
            on_progress(f'检测到已下载的 launcher 安装包，直接复用: {msi_path}')
        return msi_path
    if msi_path.exists():
        msi_path.unlink()

    if on_progress:
        on_progress(f'开始下载 py launcher: {url}')

    req = urllib.request.Request(url, headers=DOWNLOAD_HEADERS)
    resp = urllib.request.urlopen(req, timeout=300)
    downloaded = 0
    chunk_size = 1024 * 256
    with open(msi_path, 'wb') as f:
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            if total and on_progress:
                pct = int(downloaded * 100 / total)
                kb = downloaded / 1024
                total_kb = total / 1024
                on_progress(f'下载中 {pct}% ({kb:.1f}/{total_kb:.1f} KB)')

    if on_progress:
        on_progress(f'下载完成: {msi_path}（{downloaded / 1024:.1f} KB）')
    return msi_path


def _install_launcher_msi(msi_path: Path, on_progress=None) -> dict:
    """使用 msiexec 安装 py launcher MSI 包。

    返回 {success, message}
    """
    log_file = str(Path(TMP_DIR) / 'py_launcher_diag' / 'msi_install.log')
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        'msiexec', '/i', str(msi_path),
        '/passive',
        '/norestart',
        f'/log', log_file,
    ]

    if on_progress:
        on_progress('正在安装 py launcher（MSI 模式）...')

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,
            creationflags=_CREATE_NO_WINDOW,
        )
        out = (proc.stdout or b'').decode('utf-8', errors='replace')[:500]
        err = (proc.stderr or b'').decode('utf-8', errors='replace')[:500]

        if proc.returncode not in (0, 1638):
            # 读取 MSI 日志末尾获取实际错误原因
            log_tail = ''
            try:
                with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()
                    log_tail = ''.join(lines[-20:]).strip()
            except OSError:
                pass
            msg = f'MSI 安装失败（退出码 {proc.returncode}）'
            if log_tail:
                msg += f'\n日志: {log_tail[:300]}'
            elif err:
                msg += f'\n{err}'
            raise InstallError(msg)

    except subprocess.TimeoutExpired:
        raise InstallError('py launcher 安装超时（超过 5 分钟）')

    if on_progress:
        on_progress('py_launcher MSI 安装完成')

    return {'success': True, 'message': 'py launcher 安装完成'}


def _download(url: str, version: str, on_progress=None) -> Path:
    """下载安装包，返回本地文件路径"""
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f'python-{version}-amd64.exe'
    exe_path = DOWNLOAD_DIR / filename

    # 已下载完整则直接复用
    req = urllib.request.Request(url, headers=DOWNLOAD_HEADERS, method='HEAD')
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            total = int(resp.headers.get('Content-Length') or 0)
    except Exception:
        total = 0

    if exe_path.exists() and total and exe_path.stat().st_size >= total:
        if on_progress:
            on_progress(f'检测到已下载的安装包，直接复用: {exe_path}')
        return exe_path
    if exe_path.exists():
        exe_path.unlink()

    if on_progress:
        on_progress(f'开始下载: {url}')

    req = urllib.request.Request(url, headers=DOWNLOAD_HEADERS)
    resp = urllib.request.urlopen(req, timeout=300)
    downloaded = 0
    chunk_size = 1024 * 256
    with open(exe_path, 'wb') as f:
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            if total and on_progress:
                pct = int(downloaded * 100 / total)
                mb = downloaded / 1024 / 1024
                total_mb = total / 1024 / 1024
                on_progress(f'下载中 {pct}% ({mb:.1f}/{total_mb:.1f} MB)')

    if on_progress:
        on_progress(f'下载完成: {exe_path}（{downloaded / 1024 / 1024:.1f} MB）')
    return exe_path


def _install_exe(exe_path: Path, install_dir: str,
                 add_to_path=None, install_pip=None, install_py=None,
                 is_upgrade: bool = False, on_progress=None) -> dict:
    """
    执行 Python Installer 静默安装。

    add_to_path / install_pip / install_py 为 None 时：
      - 升级模式：不拼该 Option 参数，让官方 Installer 自行继承旧版设置
      - 全新安装：按默认 install_pip=True, 其他=False 处理

    返回 {python_exe, uninstall_exe, install_dir}
    升级模式下 python_exe 可能为空（Installer 忽略 TargetDir 原地覆盖），
    由调用方通过 _find_exe_from_registry 兜底。
    """
    install_dir = Path(install_dir)

    if not is_upgrade:
        install_dir.mkdir(parents=True, exist_ok=True)

    # 全新安装的默认值（None 兜底）
    if not is_upgrade:
        if add_to_path is None:
            add_to_path = False
        if install_pip is None:
            install_pip = True
        if install_py is None:
            install_py = False

    cmd = [
        str(exe_path),
        '/passive',
        f'TargetDir={install_dir}',
    ]

    # 升级模式下参数为 None → 跳过，让官方 Installer 继承旧版
    if install_pip is not None:
        cmd.append(f'Include_pip={1 if install_pip else 0}')
    if install_py is not None:
        cmd.append(f'Include_launcher={1 if install_py else 0}')
    if add_to_path is not None:
        cmd.append(f'PrependPath={1 if add_to_path else 0}')

    # 以下两个选项无论升级还是全新安装都硬编码
    cmd += [
        f'Include_test=0',
        f'InstallAllUsers=0',
    ]

    if on_progress:
        if is_upgrade:
            on_progress(f'开始升级（Installer 将原地覆盖旧版本目录）')
        else:
            on_progress(f'开始安装到: {install_dir}')
        on_progress('安装过程可能需要几分钟，请耐心等待...')

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=600,
            creationflags=_CREATE_NO_WINDOW,
        )
        out = (proc.stdout or b'').decode('utf-8', errors='replace')
        err = (proc.stderr or b'').decode('utf-8', errors='replace')

        if proc.returncode != 0:
            if proc.returncode == 1638:
                raise InstallError(
                    f'该版本 Python 已安装（退出码 1638），请先卸载旧版本或选择其他版本')
            raise InstallError(f'安装失败（退出码 {proc.returncode}）:\n{err[:500]}')

    except subprocess.TimeoutExpired:
        raise InstallError('安装超时（超过 10 分钟），请检查系统状态')

    python_exe = install_dir / 'python.exe'
    if not python_exe.exists():
        for candidate in [install_dir / 'python.exe',
                          install_dir / 'Scripts' / 'python.exe']:
            if candidate.exists():
                python_exe = candidate
                break

    uninstall_exe = ''
    uninstall_dir = install_dir
    for pattern in ['uninstall.exe', f'python-{_version_no_dots_from_path(install_dir)}-amd64.exe']:
        candidate = uninstall_dir / pattern
        if candidate.exists():
            uninstall_exe = str(candidate)
            break
    if not uninstall_exe and install_dir.exists():
        for f in install_dir.iterdir():
            if f.name.startswith('uninstall') and f.suffix == '.exe':
                uninstall_exe = str(f)
                break

    python_exe_str = str(python_exe) if python_exe.exists() else ''

    if not python_exe_str and not is_upgrade:
        raise InstallError(f'安装完成但未找到 python.exe，请检查安装目录: {install_dir}')

    if on_progress:
        if python_exe_str:
            on_progress(f'安装成功: {python_exe_str}')
        else:
            on_progress('安装完成，正在从注册表验证...')

    return {
        'python_exe': python_exe_str,
        'uninstall_exe': uninstall_exe,
        'install_dir': str(install_dir),
    }


def _version_no_dots_from_path(path: Path) -> str:
    """从路径中提取版本号（去掉点），如 Python3135 -> 3135"""
    name = path.name
    m = re.search(r'Python(\d+)', name)
    return m.group(1) if m else ''


def run_install(options: dict, on_progress=None) -> dict:
    """
    执行完整安装流程。
    options: {
        version, install_dir, add_to_path, install_pip, install_py,
        download_source,   # 可选，本次临时指定的下载源名（'auto'/None 表示走默认/自动）
        msi_url,           # 可选，显式直链；给出时跳过下载源解析（兼容旧调用）
        mode,              # 'install'（默认）或 'upgrade'
    }
    返回 {success, python_exe, install_dir, version, download_source, exe_url}
    """
    version = options['version']
    mode = options.get('mode', 'install')
    is_upgrade = (mode == 'upgrade')
    add_to_path = options.get('add_to_path')
    install_pip = options.get('install_pip')
    install_py = options.get('install_py')

    if is_upgrade:
        install_dir = _find_upgrade_target_dir(version)
        if not install_dir:
            raise InstallError(f'未检测到可升级的同系列旧版本安装目录')
    else:
        existing = storage.get_installed(version)
        if existing:
            raise InstallError(f'Python {version} 已安装到 {existing.get("install_dir")}，请先卸载')
        install_dir = options.get('install_dir') or _get_default_install_dir(version)

    explicit_url = (options.get('msi_url') or '').strip()
    if explicit_url:
        exe_url = explicit_url
        source_info = {'name': '显式直链', 'url': ''}
        if on_progress:
            on_progress(f'使用显式直链：{exe_url}')
    else:
        resolved = python_download.resolve_download(
            version,
            preferred_name=options.get('download_source'),
            on_progress=on_progress,
        )
        exe_url = resolved['exe_url']
        source_info = resolved['source']

    exe_path = _download(exe_url, version, on_progress)

    if on_progress and is_upgrade:
        on_progress(f'升级目标目录（旧版本原地覆盖）: {install_dir}')

    result = _install_exe(exe_path, install_dir, add_to_path, install_pip, install_py,
                          is_upgrade=is_upgrade, on_progress=on_progress)

    python_exe = result['python_exe']
    actual_install_dir = result['install_dir']

    if is_upgrade and not python_exe:
        python_exe = _find_exe_from_registry(version)
        if python_exe:
            actual_install_dir = str(Path(python_exe).parent)
            if on_progress:
                on_progress(f'注册表确认升级成功: {python_exe}')
        else:
            raise InstallError(
                f'升级完成但无法验证新版本 {version} 的实际安装位置，'
                f'请在 cmd 中运行 "py -0p" 查看系统探测结果')

    actual_exe_path = Path(python_exe)
    if not actual_exe_path.is_file():
        raise InstallError(f'安装验证失败：python.exe 不存在于 {python_exe}')

    if is_upgrade:
        _remove_same_minor_old_versions(version)

    from .detect import _read_registry_detail
    reg_info = _read_registry_detail(actual_install_dir)
    record = {
        'version': version,
        'install_dir': actual_install_dir,
        'python_exe': python_exe,
        'uninstall_exe': result.get('uninstall_exe', '') or reg_info.get('uninstall_exe', ''),
        'download_source': source_info.get('name', ''),
        'exe_path': str(exe_path),
        'status': 'available',
    }
    record.update(reg_info)
    storage.add_installed(record)

    return {
        'success': True,
        'version': version,
        'python_exe': python_exe,
        'install_dir': actual_install_dir,
        'download_source': source_info.get('name', ''),
        'exe_url': exe_url,
    }


def run_uninstall(version: str, on_progress=None) -> dict:
    """
    卸载指定版本的 Python。
    返回 {success, message}

    注意：由系统探测导入的记录（imported=True）不是本应用安装的，卸载时仅从
    管理列表移除，绝不物理删除解释器目录，避免误删系统中已有的 Python。
    """
    record = storage.get_installed(version)
    if not record:
        return {'success': False, 'message': f'未找到 Python {version} 的安装记录'}

    # 导入的系统 Python：仅从管理列表移除，不触碰磁盘文件
    if record.get('imported'):
        storage.remove_installed(version)
        if on_progress:
            on_progress(f'已从管理列表移除导入的 Python {version}（未删除系统文件）')
        return {'success': True,
                'message': f'已从管理列表移除 Python {version}（导入的系统 Python 不会被删除）'}

    uninstall_exe = record.get('uninstall_exe', '')
    install_dir = record.get('install_dir', '')

    if uninstall_exe and Path(uninstall_exe).exists():
        if on_progress:
            on_progress(f'执行卸载程序: {uninstall_exe}')
        try:
            proc = subprocess.run(
                [uninstall_exe, '/quiet', '/norestart'],
                capture_output=True,
                timeout=300,
                creationflags=_CREATE_NO_WINDOW,
            )
            if proc.returncode != 0:
                if on_progress:
                    on_progress(f'卸载程序返回退出码 {proc.returncode}')
        except subprocess.TimeoutExpired:
            if on_progress:
                on_progress('卸载超时')
        except Exception as e:
            if on_progress:
                on_progress(f'卸载程序执行失败: {e}')
    else:
        if on_progress:
            on_progress('未找到卸载程序，将手动删除安装目录')

    # 删除安装目录
    if install_dir and Path(install_dir).exists():
        if on_progress:
            on_progress(f'删除安装目录: {install_dir}')
        try:
            shutil.rmtree(install_dir, ignore_errors=True)
        except Exception as e:
            if on_progress:
                on_progress(f'删除目录失败: {e}')

    # 清除记录
    storage.remove_installed(version)

    if on_progress:
        on_progress(f'Python {version} 卸载完成')
    return {'success': True, 'message': f'Python {version} 已卸载'}