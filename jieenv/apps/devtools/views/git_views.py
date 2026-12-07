import os
import sys
import json
import logging

from django.urls import reverse
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.generic.base import TemplateView
from django.views.decorators.http import require_POST, require_GET

from jiecore import tasks
from jiecore.op_log import log_operation

from apps.devtools.views import DevtoolsMixin
from apps.devtools.services.git.installer import (
    get_git_latest, get_git_options, git_detect_installed,
    download_git, run_silent_install, run_silent_uninstall,
    git_needs_upgrade,
    GitError,
)
from apps.devtools.services.git.config import GIT_DEFAULT_INSTALL_DIR

logger = logging.getLogger(__name__)


class GitVersionsView(DevtoolsMixin, TemplateView):
    template_name = 'devtools/git/versions.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Git 版本'
        context['breadcrumb'] = [
            {'title': '开发工具', 'href': reverse('devtools:index'), 'active': False},
            {'title': 'Git 版本', 'href': None, 'active': True},
        ]
        try:
            latest = get_git_latest(refresh=False, allow_fetch=False)
        except Exception:
            latest = {}
        current_git = get_git_options() or {}
        current_ver = current_git.get('DisplayVersion', '')
        latest_ver = latest.get('productVersion', '')
        context['need_fetch'] = not latest
        context['latest'] = latest
        context['current_git'] = current_git
        if current_git:
            context['git_needs_upgrade'] = git_needs_upgrade(current_ver, latest_ver)
        else:
            context['git_needs_upgrade'] = False
        context['latest_json'] = json.dumps(latest, ensure_ascii=False)
        return context


class GitInstallView(DevtoolsMixin, TemplateView):
    template_name = 'devtools/git/install.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        current_git = get_git_options()
        context['page_title'] = '安装 Git for Windows'
        context['breadcrumb'] = [
            {'title': '开发工具', 'href': reverse('devtools:index'), 'active': False},
            {'title': 'Git 版本', 'href': reverse('devtools:git_versions'), 'active': False},
            {'title': '安装 Git', 'href': None, 'active': True},
        ]
        try:
            latest = get_git_latest(refresh=False, allow_fetch=False)
        except Exception:
            latest = {}
        current_ver = (current_git or {}).get('DisplayVersion', '')
        latest_ver = latest.get('productVersion', '')
        if current_git:
            context['is_upgrade'] = git_needs_upgrade(current_ver, latest_ver)
        else:
            context['is_upgrade'] = False
        if current_git and current_git.get('InstallLocation'):
            default_install_dir = current_git['InstallLocation'].rstrip('\\/')
        else:
            default_install_dir = GIT_DEFAULT_INSTALL_DIR
        context['default_install_dir'] = default_install_dir
        context['latest'] = latest
        context['latest_error'] = ''
        context['current_git'] = current_git
        return context


class GitDetailView(DevtoolsMixin, TemplateView):
    template_name = 'devtools/git/detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Git for Windows - 详细信息'
        context['breadcrumb'] = [
            {'title': '开发工具', 'href': reverse('devtools:index'), 'active': False},
            {'title': 'Git - 详细信息', 'href': None, 'active': True},
        ]
        context['git'] = get_git_options()
        return context


class GitUninstallView(DevtoolsMixin, TemplateView):
    template_name = 'devtools/git/uninstall.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = '卸载 Git for Windows'
        context['breadcrumb'] = [
            {'title': '开发工具', 'href': reverse('devtools:index'), 'active': False},
            {'title': '卸载 Git', 'href': None, 'active': True},
        ]
        context['git'] = get_git_options()
        return context


@require_POST
def api_fetch_git_latest(request):
    try:
        info = get_git_latest(refresh=True)
        return JsonResponse({'code': 0, 'msg': '抓取成功', 'data': info})
    except Exception as e:
        logger.exception('抓取 Git 最新版本失败')
        return JsonResponse({'code': 1, 'msg': f'抓取失败：{e}'})


@require_POST
def api_git_install(request):
    raw_dir = (request.POST.get('install_dir') or '').strip()
    install_dir = raw_dir
    mirror_key = (request.POST.get('mirror_key') or '').strip()

    import logging as _logging
    _logging.getLogger(__name__).info(f'api_git_install POST raw_dir={raw_dir!r} mirror_key={mirror_key!r}')

    if not install_dir:
        install_dir = GIT_DEFAULT_INSTALL_DIR

    if not install_dir.lower().endswith('git'):
        install_dir = os.path.join(install_dir, 'Git')

    try:
        latest = get_git_latest(refresh=False, allow_fetch=False)
    except Exception as e:
        return JsonResponse({'success': False, 'message': f'获取 Git 最新版失败: {e}'})

    mirrors = latest.get('mirrors', [])
    if not mirrors:
        return JsonResponse({'success': False, 'message': '没有可用的下载地址，请先从官网抓取最新版本'})

    ordered = []
    if mirror_key:
        for m in mirrors:
            if m.get('key') == mirror_key:
                ordered.append(m)
                break
    for m in mirrors:
        if m not in ordered:
            ordered.append(m)

    download_urls = [m['url'] for m in ordered if m.get('url')]
    if not download_urls:
        return JsonResponse({'success': False, 'message': '没有可用的下载地址'})

    filename = latest.get('filename', '')
    version = latest.get('productVersion', '')

    task = tasks.create_task('install_git',
                             meta={'install_dir': install_dir, 'version': version,
                                   'mirror_key': mirror_key},
                             title=f'安装 Git for Windows {version}')
    tasks.append_log(task, f'安装任务已创建: Git for Windows {version} -> {install_dir}')
    tasks.run_in_thread(task, _run_install_git, download_urls, install_dir, filename, version)
    return JsonResponse({'success': True, 'task_id': task['task_id']})


def _run_install_git(task: dict, download_urls: list, install_dir: str, filename: str, version: str):
    def on_step(message):
        tasks.append_log(task, message)
        tasks.set_progress(task, stage=message)

    on_step(f'开始下载 Git for Windows {version} 安装包...')
    tasks.set_progress(task, progress=5)
    try:
        pkg_path = download_git(download_urls, filename, on_progress=on_step)
    except Exception as e:
        task['result'] = {'success': False, 'message': f'下载 Git 安装包失败: {e}'}
        raise
    tasks.set_progress(task, progress=50, stage='下载完成，准备安装')

    try:
        code = run_silent_install(pkg_path, install_dir=install_dir, on_progress=on_step)
    except GitError as e:
        task['result'] = {'success': False, 'message': str(e)}
        raise
    except OSError as e:
        task['result'] = {'success': False, 'message': f'静默安装失败: {e}'}
        raise

    if code != 0:
        task['result'] = {'success': False, 'message': f'Git 安装异常，退出码 {code}'}
        raise RuntimeError(f'Git 安装异常，退出码 {code}')

    on_step('Git for Windows 安装完成。')
    tasks.set_progress(task, progress=100, stage='安装成功')
    try:
        git_detect_installed()
    except Exception as e:
        logger.warning('安装后刷新 Git 信息失败: %s', e)
    task['result'] = {'success': True, 'message': f'Git for Windows {version} 安装成功',
                      'install_dir': install_dir}
    log_operation('devtools', f'安装 Git for Windows {version}', detail=f'安装目录 {install_dir}')


@require_POST
def api_git_uninstall(request):
    git = get_git_options()
    if not git:
        return JsonResponse({'success': False, 'message': '未检测到已安装的 Git'})

    uninstall_cmd = (git.get('QuietUninstallString') or git.get('UninstallString') or '').strip()
    if not uninstall_cmd:
        return JsonResponse({'success': False, 'message': 'Git 安装信息缺少卸载命令'})

    task = tasks.create_task('uninstall_git', meta={'uninstall_cmd': uninstall_cmd},
                             title=f'卸载 Git for Windows')
    tasks.append_log(task, f'卸载任务已创建: {uninstall_cmd}')
    tasks.run_in_thread(task, _run_uninstall_git)
    return JsonResponse({'success': True, 'task_id': task['task_id']})


def _run_uninstall_git(task: dict):
    def on_step(message):
        tasks.append_log(task, message)
        tasks.set_progress(task, stage=message)

    install_info = git_detect_installed()
    if not install_info:
        on_step('未检测到已安装的 Git，跳过卸载。')
        task['result'] = {'success': True, 'message': '未检测到 Git，无需卸载'}
        tasks.set_progress(task, progress=100, stage='无需卸载')
        return

    try:
        code = run_silent_uninstall(install_info=install_info, on_progress=on_step)
    except GitError as e:
        task['result'] = {'success': False, 'message': str(e)}
        raise
    except OSError as e:
        task['result'] = {'success': False, 'message': f'静默卸载失败: {e}'}
        raise

    if code != 0:
        task['result'] = {'success': False, 'message': f'Git 卸载异常，退出码 {code}'}
        raise RuntimeError(f'Git 卸载异常，退出码 {code}')

    on_step('Git for Windows 卸载完成。')
    tasks.set_progress(task, progress=100, stage='卸载成功')
    git_detect_installed()
    task['result'] = {'success': True, 'message': 'Git for Windows 卸载完成'}
    log_operation('devtools', '卸载 Git for Windows')


@require_POST
def api_git_check_dir(request):
    import pathlib
    target = (request.POST.get('path') or '').strip()
    if not target:
        return JsonResponse({'success': False, 'message': '路径不能为空'})

    p = pathlib.Path(target)
    parent = p.parent
    parent_exists = parent.exists() if parent else False

    if not parent_exists:
        return JsonResponse({
            'success': True, 'exists': False, 'is_dir': False, 'is_empty': True,
            'has_git': False, 'parent_exists': False,
            'message': f'父目录不存在：{parent}，安装时将自动创建',
            'level': 'warn',
        })

    if not p.exists():
        return JsonResponse({
            'success': True, 'exists': False, 'is_dir': False, 'is_empty': True,
            'has_git': False, 'parent_exists': True,
            'message': '目录不存在，安装时将自动创建',
            'level': 'info',
        })

    if not p.is_dir():
        return JsonResponse({
            'success': False, 'exists': True, 'is_dir': False, 'is_empty': False,
            'has_git': False, 'parent_exists': True,
            'message': '目标路径是一个文件，不是目录',
            'level': 'error',
        })

    entries = list(p.iterdir())
    is_empty = len(entries) == 0
    has_git = any('git' in (e.name or '').lower() for e in entries)

    if has_git:
        return JsonResponse({
            'success': True, 'exists': True, 'is_dir': True, 'is_empty': False,
            'has_git': True, 'parent_exists': True,
            'message': '目录中已存在 Git 相关文件，继续安装可能覆盖现有版本',
            'level': 'warn',
        })

    if is_empty:
        return JsonResponse({
            'success': True, 'exists': True, 'is_dir': True, 'is_empty': True,
            'has_git': False, 'parent_exists': True,
            'message': '空目录，可以安全安装',
            'level': 'ok',
        })

    return JsonResponse({
        'success': True, 'exists': True, 'is_dir': True, 'is_empty': False,
        'has_git': False, 'parent_exists': True,
        'message': '目录非空（但未发现 Git），继续安装可能与已有文件混淆',
        'level': 'warn',
    })


@require_GET
def api_git_info_refresh(request):
    try:
        git_detect_installed()
        return JsonResponse({'code': 0, 'msg': '刷新成功'})
    except Exception as e:
        logger.warning('刷新本机 Git 信息失败: %s', e)
        return JsonResponse({'code': 1, 'msg': f'刷新失败：{e}'})


@require_POST
def api_git_version_test(request):
    install_dir = (request.POST.get('install_dir') or '').strip()
    if not install_dir:
        git = get_git_options()
        install_dir = (git or {}).get('InstallLocation', '')

    if not install_dir:
        return JsonResponse({'success': False, 'message': '未找到 Git 安装目录'})

    import subprocess
    git_exe = os.path.join(install_dir, 'cmd', 'git.exe')
    if not os.path.exists(git_exe):
        git_exe = os.path.join(install_dir, 'bin', 'git.exe')
    if not os.path.exists(git_exe):
        return JsonResponse({'success': False,
                             'message': f'未找到 git.exe（已查找 cmd/git.exe 和 bin/git.exe）'})

    try:
        result = subprocess.run(
            [git_exe, '--version'],
            capture_output=True, text=True, timeout=10,
            creationflags=0x08000000 if sys.platform == 'win32' else 0
        )
        output = result.stdout.strip() or result.stderr.strip()
        if result.returncode == 0:
            return JsonResponse({'success': True, 'message': output})
        return JsonResponse({'success': False,
                             'message': f'git --version 返回错误（退出码 {result.returncode}）：{output}'})
    except subprocess.TimeoutExpired:
        return JsonResponse({'success': False, 'message': 'git --version 执行超时'})
    except Exception as e:
        return JsonResponse({'success': False, 'message': f'执行失败：{e}'})