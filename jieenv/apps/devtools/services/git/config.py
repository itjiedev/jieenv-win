import os

from apps.devtools.config import DATA_DIR, DOWNLOAD_DIR, DEV_TOOLS_INSTALL_ROOT

GIT_DIR = os.path.join(DATA_DIR, 'git')
GIT_DOWNLOAD_DIR = os.path.join(DOWNLOAD_DIR, 'git')
GIT_LATEST_CACHE_FILE = os.path.join(GIT_DIR, 'git_latest_cache.json')
GIT_INSTALLED_FILE = os.path.join(GIT_DIR, 'git_installed.json')

GIT_DEFAULT_INSTALL_DIR = str(DEV_TOOLS_INSTALL_ROOT / 'Git')

GIT_SCRAPE_URL = 'https://git-scm.com/install/windows'

GIT_MIRRORS = [
    {
        'key': 'tsinghua',
        'label': '清华大学镜像',
        'base': 'https://mirrors.tuna.tsinghua.edu.cn/github-release/git-for-windows/git/LatestRelease',
        'build_url': lambda filename, ver_info: f"https://mirrors.tuna.tsinghua.edu.cn/github-release/git-for-windows/git/LatestRelease/{filename}",
    },
    {
        'key': 'njuyun',
        'label': '南京大学镜像',
        'base': 'https://mirrors.nju.edu.cn/github-release/git-for-windows/git/LatestRelease',
        'build_url': lambda filename, ver_info: f"https://mirrors.nju.edu.cn/github-release/git-for-windows/git/LatestRelease/{filename}",
    },
    {
        'key': 'npmmirror',
        'label': 'npmmirror 镜像',
        'base': 'https://registry.npmmirror.com/-/binary/git-for-windows',
        'build_url': lambda filename, vi: f"https://registry.npmmirror.com/-/binary/git-for-windows/v{vi['productVersion'].replace('(', '.windows.').replace(')', '')}/{filename}",
    },
    {
        'key': 'huawei',
        'label': '华为云镜像',
        'base': 'https://mirrors.huaweicloud.com/git-for-windows',
        'build_url': lambda filename, vi: f"https://mirrors.huaweicloud.com/git-for-windows/v{vi['productVersion'].replace('(', '.windows.').replace(')', '')}/{filename}",
    },
]

GIT_LATEST_TTL = 48 * 3600
GIT_INSTALL_TIMEOUT = 300
GIT_DOWNLOAD_RETRIES = 3
GIT_DOWNLOAD_TIMEOUT = 30