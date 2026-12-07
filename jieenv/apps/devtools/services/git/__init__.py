def register_devtool():
    from apps.devtools.services.git.installer import git_detect_installed

    info = {
        'tool_id': 'git',
        'label': 'Git for Windows',
        'category': 'vcs',
        'sort': 50,
        'icon_static': 'devtools/tools-img/git.svg',
        'official_url': 'https://git-scm.com/download/win',
        'detail_viewname': 'devtools:git_detail',
        'install_viewname': 'devtools:git_versions',
        'start_viewname': '',
        'install_check_fn': git_detect_installed,
    }

    try:
        from jiecore.provider_catalog import register_provider
        register_provider({
            'category': 'vcs',
            'provider_id': 'git',
            'app_name': 'devtools',
            'label': 'Git for Windows',
            'icon': 'fa-solid fa-code-branch',
            'info': info,
        })
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning('Git provider 注册失败: %s', e)

    return info