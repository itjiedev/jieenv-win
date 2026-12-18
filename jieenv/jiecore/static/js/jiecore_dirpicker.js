/**
 * JieCore 通用目录/文件选择器（资源管理器风格 v2）
 * 依赖: jQuery + layui（layout_base.html 已全局引入）
 *
 * 用法:
 *     JieDirPicker.open({
 *         title: '选择目录',               // 可选，弹窗标题
 *         initialPath: 'D:\\Programs',    // 可选，初始目录（文件模式下可为文件全路径），为空从盘符开始
 *         mode: 'dir',                    // 可选，'dir' 选目录（默认）/ 'file' 选文件
 *         fileTypes: ['.zip', '.ini'],    // 可选，文件模式下的扩展名过滤，缺省不限类型
 *         onSelect: function (path) {},   // 用户确认选择后的回调
 *         showBreadcrumb: true,           // 可选，默认 true，显示面包屑导航
 *         showDiskCards: true,            // 可选，默认 true，盘符列表显示容量卡片
 *         showMtimeSize: true,            // 可选，默认 true，列表显示修改日期/大小
 *         showNewFolder: false,           // 可选，默认 false，显示新建文件夹按钮
 *         showOpenExplorer: false         // 可选，默认 false，显示在资源管理器中打开按钮
 *     });
 *
 * 后端接口: GET /jiecore/api/fs/dirs/?path=xxx[&files=1&exts=.zip,.ini]（jiecore.api_fs_dirs）
 *          POST /jiecore/api/fs/mkdir/    （jiecore.api_fs_mkdir，新建目录）
 *          POST /jiecore/api/fs/open-dir/ （jiecore.api_fs_open_dir，打开资源管理器）
 */
(function () {
    'use strict';

    var API_FS_DIRS = '/jiecore/api/fs/dirs/';
    var API_FS_MKDIR = '/jiecore/api/fs/mkdir/';
    var API_FS_OPEN_DIR = '/jiecore/api/fs/open-dir/';
    var API_FS_RENAME = '/jiecore/api/fs/rename/';
    var API_FS_RECYCLE = '/jiecore/api/fs/recycle/';

    function esc(text) {
        return $('<span>').text(text == null ? '' : String(text)).html();
    }

    function joinPath(base, name) {
        if (!base) return name;
        if (/[\\/]$/.test(base)) return base + name;
        return base + '\\' + name;
    }

    function fileIcon(name) {
        var ext = (name.split('.').pop() || '').toLowerCase();
        if (ext === 'zip' || ext === 'rar' || ext === '7z' || ext === 'tar' || ext === 'gz') return 'file-zip-o';
        if (ext === 'txt' || ext === 'log' || ext === 'ini' || ext === 'md' || ext === 'json') return 'file-text-o';
        return 'file-o';
    }

    function formatSize(bytes) {
        if (!bytes) return '-';
        var units = ['B', 'KB', 'MB', 'GB', 'TB'];
        var i = 0, v = bytes;
        while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
        return v.toFixed(v >= 10 ? 0 : 1) + ' ' + units[i];
    }

    function buildBreadcrumb(path) {
        if (!path) return '';
        var parts = path.split(/[\\/]/).filter(Boolean);
        var items = [];
        var cumul = '';
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i];
            if (i === 0) cumul = p + '\\';
            else cumul = cumul + '\\' + p;
            if (i > 0) items.push('<span class="text-muted mx-1">/</span>');
            items.push('<a href="javascript:void(0)" class="jdp-bc" data-path="' + esc(cumul) + '">' + esc(p) + '</a>');
        }
        return items.join('');
    }

    function renderDiskCards(disks) {
        if (!disks || !disks.length) return '<div class="text-center text-muted py-4">未检测到磁盘</div>';
        var cards = disks.map(function (d) {
            var barColor = d.percent_used > 90 ? 'bg-danger' : (d.percent_used > 70 ? 'bg-warning' : 'bg-primary');
            var label = d.volume_name ? esc(d.volume_name) + ' (' + esc(d.drive) + ')' : esc(d.drive);
            return '<div class="col-md-4 col-sm-6 col-12 mb-2">' +
                '<div class="card jdp-disk-card" data-path="' + esc(d.path) + '" style="cursor:pointer;border:1px solid #dee2e6;">' +
                '<div class="card-body p-2">' +
                '<div class="d-flex justify-content-between align-items-center mb-1">' +
                '<span style="font-weight:bold;"><i class="fa fa-hdd text-primary mr-1"></i>' + label + '</span>' +
                '<span style="font-size:12px;color:#888;">' + d.percent_used + '%</span>' +
                '</div>' +
                '<div class="progress" style="height:8px;">' +
                '<div class="progress-bar ' + barColor + '" style="width:' + d.percent_used + '%"></div>' +
                '</div>' +
                '<div style="font-size:12px;color:#888;margin-top:4px;">' +
                '可用 ' + formatSize(d.free) + ' / 共 ' + formatSize(d.total) +
                '</div>' +
                '</div></div></div>';
        });
        return '<div class="row">' + cards.join('') + '</div>';
    }

    function renderTable(dirsDetail, filesDetail, showMtimeSize) {
        var html = '<table class="table table-sm table-hover mb-0">';
        html += '<thead><tr>';
        html += '<th style="width:40px;"></th>';
        html += '<th>名称</th>';
        if (showMtimeSize) {
            html += '<th style="width:140px;">修改日期</th>';
            html += '<th style="width:100px;text-align:right;">大小</th>';
        }
        html += '</tr></thead><tbody>';

        (dirsDetail || []).forEach(function (d) {
            html += '<tr class="jdp-row" data-kind="dir" data-path="' + esc(d.path) + '" style="cursor:pointer;">';
            html += '<td><i class="fa fa-folder text-warning"></i></td>';
            html += '<td>' + esc(d.name) + '</td>';
            if (showMtimeSize) {
                html += '<td style="color:#888;">' + esc(d.mtime || '') + '</td>';
                html += '<td style="text-align:right;color:#aaa;">-</td>';
            }
            html += '</tr>';
        });

        (filesDetail || []).forEach(function (f) {
            html += '<tr class="jdp-row" data-kind="file" data-path="' + esc(f.path) + '" style="cursor:pointer;">';
            html += '<td><i class="fa fa-' + fileIcon(f.name) + ' text-muted"></i></td>';
            html += '<td>' + esc(f.name) + '</td>';
            if (showMtimeSize) {
                html += '<td style="color:#888;">' + esc(f.mtime || '') + '</td>';
                html += '<td style="text-align:right;color:#888;">' + formatSize(f.size) + '</td>';
            }
            html += '</tr>';
        });

        html += '</tbody></table>';
        return html;
    }

    function open(options) {
        options = options || {};
        var fileMode = options.mode === 'file';
        var exts = (options.fileTypes || []).filter(Boolean).join(',');

        var defaults = {
            showBreadcrumb: true,
            showDiskCards: true,
            showMtimeSize: true,
            showNewFolder: true,
            showOpenExplorer: true,
            showRename: true,
            showRecycle: true,
            showHidden: true
        };
        var flags = $.extend({}, defaults, options);

        layui.use('layer', function () {
            var layer = layui.layer;

            var state = { current: '', parent: '', selected: '', fallback: false };
            var showHiddenState = false;

            var toolbarHtml = '<div class="mb-2 d-flex align-items-center">' +
                '<button class="btn btn-outline-secondary btn-sm" id="jdp-root" title="磁盘分区"><i class="fa fa-desktop"></i></button>' +
                '<button class="btn btn-outline-secondary btn-sm ml-1" id="jdp-up" title="上级目录"><i class="fa fa-arrow-up"></i></button>' +
                '<button class="btn btn-outline-secondary btn-sm ml-1" id="jdp-refresh" title="刷新"><i class="fa fa-refresh"></i></button>';
            if (flags.showHidden) {
                toolbarHtml += '<button class="btn btn-outline-secondary btn-sm ml-1" id="jdp-hidden" title="显示隐藏文件/文件夹"><i class="fa fa-eye-slash"></i></button>';
            }
            if (flags.showOpenExplorer) {
                toolbarHtml += '<button class="btn btn-outline-info btn-sm ml-1" id="jdp-open-exp" title="在资源管理器中打开"><i class="fa fa-folder-open"></i></button>';
            }
            toolbarHtml += '<span style="display:inline-block;width:12px;"></span>';
            if (flags.showNewFolder) {
                toolbarHtml += '<button class="btn btn-outline-primary btn-sm ml-1" id="jdp-mkdir" title="新建文件夹"><i class="fa fa-plus"></i></button>';
            }
            if (flags.showRename) {
                toolbarHtml += '<button class="btn btn-outline-warning btn-sm ml-1" id="jdp-rename" title="重命名"><i class="fa fa-pencil"></i></button>';
            }
            if (flags.showRecycle) {
                toolbarHtml += '<button class="btn btn-outline-danger btn-sm ml-1" id="jdp-recycle" title="删除到回收站"><i class="fa fa-trash"></i></button>';
            }
            toolbarHtml += '</div>';

            var breadcrumbHtml = flags.showBreadcrumb
                ? '<div id="jdp-breadcrumb" class="mb-2" style="font-size:14px;color:#555;"></div>'
                : '';

            var html = '<div style="padding:10px 15px;">' +
                toolbarHtml + breadcrumbHtml +
                '<div id="jdp-list" style="border:1px solid #dee2e6;border-radius:3px;background:#fff;"></div>' +
                '<div id="jdp-selected" class="mt-2" style="font-size:14px;color:#c00;word-break:break-all;"></div>' +
                '</div>';

            var layerIdx = layer.open({
                type: 1,
                title: options.title || (fileMode ? '选择文件' : '选择目录'),
                area: ['680px', '500px'],
                content: html,
                btn: ['确定选择', '取消'],
                success: function () {
                    var initial = options.initialPath || '';
                    load(initial);
                },
                yes: function () {
                    if (fileMode) { confirmPick(state.selected); return; }
                    confirmPick(state.selected || state.current);
                }
            });

            function confirmPick(picked) {
                if (!picked) {
                    layer.msg(fileMode ? '请先选择一个文件' : '请先选择一个目录', {icon: 2});
                    return;
                }
                layer.close(layerIdx);
                if (typeof options.onSelect === 'function') {
                    options.onSelect(picked);
                }
            }

            function load(path) {
                var $list = $('#jdp-list');
                $list.html('<div class="text-center text-muted py-4">加载中...</div>');
                var params = {path: path};
                if (fileMode) { params.files = 1; if (exts) params.exts = exts; }
                if (showHiddenState) { params.hidden = 1; }
                $.get(API_FS_DIRS, params).done(function (res) {
                    if (!res || !res.success) {
                        $list.html('<div class="text-center text-danger py-4">' +
                            esc((res && res.message) || '加载失败') + '</div>');
                        return;
                    }
                    state.current = res.path;
                    state.parent = res.parent;
                    if (res.selected) {
                        state.selected = joinPath(res.path, res.selected);
                    } else {
                        state.selected = res.path;
                    }
                    $('#jdp-up').prop('disabled', !res.parent && !res.path);
                    if (flags.showBreadcrumb) {
                        $('#jdp-breadcrumb').html(buildBreadcrumb(res.fallback ? (res.requested || '') : res.path));
                    }
                    var isDriveList = !res.path;
                    if (res.fallback) {
                        state.fallback = true;
                        state.current = '';
                        state.parent = '';
                        state.selected = res.requested || '';
                        $list.css('border', '1px solid #dee2e6').html('');
                        updateSelectedTip();
                    } else {
                        state.fallback = false;
                    }
                    if (state.fallback) {}
                    else if (isDriveList && flags.showDiskCards && res.disk_info) {
                        $list.css('border', 'none').html(renderDiskCards(res.disk_info));
                        updateSelectedTip();
                    } else {
                        $list.css('border', '1px solid #dee2e6').html(renderTable(res.dirs_detail || [],
                            fileMode ? (res.files_detail || []) : [],
                            flags.showMtimeSize));
                        highlight();
                        updateSelectedTip();
                    }
                }).fail(function () {
                    $list.html('<div class="text-center text-danger py-4">请求失败</div>');
                });
            }

            function highlight() {
                $('#jdp-list .jdp-row').each(function () {
                    var $it = $(this);
                    $it.css('background', $it.data('path') === state.selected ? '#e7f1ff' : '');
                });
            }

            function updateSelectedTip() {
                var emptyTip = fileMode
                    ? '未选择文件（双击进入目录，单击选中文件' + (exts ? '，仅显示 ' + esc(exts) + ' 类型' : '') + '）'
                    : '未选择目录（双击进入，单击选中；不选中则提交当前目录）';
                if (state.fallback && state.selected) {
                    $('#jdp-selected').html('已选择: <b>' + esc(state.selected) + '</b>' +
                        '<span style="color:#999;font-size:12px;margin-left:8px;">（路径不存在）</span>');
                } else {
                    $('#jdp-selected').html(state.selected
                        ? '已选择: <b>' + esc(state.selected) + '</b>' : emptyTip);
                }
            }

            $('#jdp-list').on('click', '.jdp-row', function () {
                var $it = $(this);
                if (fileMode && $it.data('kind') === 'dir') return;
                state.selected = $it.data('path');
                highlight();
                updateSelectedTip();
            }).on('dblclick', '.jdp-row', function () {
                var $it = $(this);
                if ($it.data('kind') === 'dir') { load($it.data('path')); }
                else if (fileMode) { confirmPick($it.data('path')); }
            });

            $('#jdp-list').on('click', '.jdp-disk-card', function () {
                load($(this).data('path'));
            });

            $('#jdp-breadcrumb').on('click', '.jdp-bc', function () {
                load($(this).data('path'));
            });

            $('#jdp-root').on('click', function () { load(''); });

            $('#jdp-up').on('click', function () {
                if (state.parent || state.current) load(state.parent || '');
            });

            $('#jdp-refresh').on('click', function () {
                load(state.current || state.selected || '');
            });

            $('#jdp-hidden').on('click', function () {
                showHiddenState = !showHiddenState;
                var $btn = $(this);
                if (showHiddenState) {
                    $btn.html('<i class="fa fa-eye"></i>').attr('title', '隐藏文件/文件夹');
                } else {
                    $btn.html('<i class="fa fa-eye-slash"></i>').attr('title', '显示隐藏文件/文件夹');
                }
                load(state.current || '');
            });

            $('#jdp-mkdir').on('click', function () {
                layer.prompt({title: '输入新文件夹名（仅英文、数字、-、_）', formType: 0}, function (name, idx) {
                    if (!/^[a-zA-Z0-9\-_]+$/.test(name)) {
                        layer.msg('只能输入英文、数字、中划线(-)和下划线(_)', {icon: 2}); return;
                    }
                    if (!state.current) { layer.msg('请先选择要在哪个盘创建', {icon: 2}); return; }
                    $.post(API_FS_MKDIR, {path: state.current, name: name}).done(function (res) {
                        if (res && res.success) {
                            layer.close(idx); layer.msg('创建成功', {icon: 1}); load(state.current);
                        } else {
                            layer.msg((res && res.message) || '创建失败', {icon: 2});
                        }
                    }).fail(function () { layer.msg('请求失败', {icon: 2}); });
                });
            });

            $('#jdp-open-exp').on('click', function () {
                var path = state.selected || state.current;
                if (!path) { layer.msg('请先选择一个目录', {icon: 2}); return; }
                $.post(API_FS_OPEN_DIR, {path: path}).done(function (res) {
                    layer.msg((res && res.success) ? '已打开资源管理器' :
                        ((res && res.message) || '打开失败'), {icon: (res && res.success) ? 1 : 2});
                }).fail(function () { layer.msg('请求失败', {icon: 2}); });
            });

            $('#jdp-rename').on('click', function () {
                var target = state.selected;
                if (!target) { layer.msg('请先选择一个文件或文件夹', {icon: 2}); return; }
                var oldName = target.split(/[\\/]/).pop();
                layer.prompt({title: '输入新名称', formType: 0, value: oldName}, function (name, idx) {
                    name = name.trim();
                    if (!name) { layer.msg('名称不能为空', {icon: 2}); return; }
                    if (/[\\\/]/.test(name)) { layer.msg('名称不能包含路径分隔符', {icon: 2}); return; }
                    $.post(API_FS_RENAME, {path: target, name: name}).done(function (res) {
                        if (res && res.success) {
                            layer.close(idx);
                            layer.msg('重命名成功', {icon: 1});
                            state.selected = res.path;
                            load(state.current || '');
                        } else {
                            layer.msg((res && res.message) || '重命名失败', {icon: 2});
                        }
                    }).fail(function () { layer.msg('请求失败', {icon: 2}); });
                });
            });

            $('#jdp-recycle').on('click', function () {
                var target = state.selected;
                if (!target) { layer.msg('请先选择一个文件或文件夹', {icon: 2}); return; }
                layer.confirm('确定将 <b>' + esc(target.split(/[\\/]/).pop()) + '</b> 移至回收站？',
                    {title: '删除确认', icon: 3}, function (idx) {
                        $.post(API_FS_RECYCLE, {path: target}).done(function (res) {
                            if (res && res.success) {
                                layer.close(idx);
                                layer.msg('已移至回收站', {icon: 1});
                                state.selected = '';
                                if (state.fallback) { load(state.current || state.parent || ''); }
                                else { load(state.current || ''); }
                            } else {
                                layer.msg((res && res.message) || '删除失败', {icon: 2});
                            }
                        }).fail(function () { layer.msg('请求失败', {icon: 2}); });
                    });
            });
        });
    }

    window.JieDirPicker = {open: open};
})();