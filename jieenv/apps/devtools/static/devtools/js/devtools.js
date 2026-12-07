layui.use(['layer', 'jquery', 'util'], function () {
    var layer = layui.layer, $ = layui.$, util = layui.util;

    var $search = $('#toolSearchInput');
    var $clear = $('#toolSearchClear');
    var $empty = $('#toolSearchEmpty');

    function doFilter() {
        var q = $.trim($search.val()).toLowerCase();
        var cards = $('.tool-card');
        var visibleCount = 0;
        cards.each(function () {
            var $c = $(this);
            if (!q) {
                $c.show();
                visibleCount++;
                return;
            }
            var label = ($c.data('tool-label') || '').toLowerCase();
            var id = ($c.data('tool-id') || '').toLowerCase();
            if (label.indexOf(q) >= 0 || id.indexOf(q) >= 0) {
                $c.show();
                visibleCount++;
            } else {
                $c.hide();
            }
        });
        $clear.toggle(!!q);
        $empty.toggle(!!q && visibleCount === 0);
    }

    $search.on('input', doFilter);
    $clear.on('click', function () {
        $search.val('').focus();
        doFilter();
    });

    util.on('lay-on', {
        startTool: function () {
            var url = $(this).data('api-start');
            var label = $(this).data('tool-label') || '';
            if (!url) {
                layer.msg('该工具暂不支持启动', { icon: 0, time: 2000 });
                return;
            }
            var loadIndex = layer.load(2, { shade: 0.2 });
            $.post(url, {}).done(function (res) {
                layer.close(loadIndex);
                if (!res || !res.success) {
                    layer.msg((res && res.message) || '启动失败', { icon: 2, time: 4000 });
                    return;
                }
                layer.msg(label + ' 启动中…', { icon: 1, time: 1500 });
                if (res.task_id && window.JieTaskLog) {
                    JieTaskLog.open({
                        title: '启动 ' + label,
                        taskId: res.task_id,
                        onSuccess: function () {},
                        onFail: function () {}
                    });
                }
            }).fail(function (xhr) {
                layer.close(loadIndex);
                var msg = (!xhr || !xhr.status) ? '无法连接后台服务' :
                          (xhr.status === 403 ? 'CSRF 校验未通过' : '启动请求失败 (HTTP ' + xhr.status + ')');
                layer.msg(msg, { icon: 2, time: 4000 });
            });
        }
    });
});