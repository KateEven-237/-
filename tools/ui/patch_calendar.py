# -*- coding: utf-8 -*-
"""把「全部日期」下拉换成 Windows 风格的年/月/日日历选择器（无数据日期置灰）。"""
import io
import re

PATH = r"myApp/templates/table_live.html"

CAL_HTML = """<div class="cal-wrap" id="calWrap">
                                        <button type="button" class="form-control cal-btn" id="calBtn">
                                            <i class="ti-calendar" style="margin-right:6px;"></i><span id="calLabel">{% if selected_date %}{{ selected_date }}{% else %}全部日期{% endif %}</span>
                                        </button>
                                        <input type="hidden" name="date" id="dateInput" value="{{ selected_date }}">
                                        <div class="cal-pop" id="calPop">
                                            <div class="cal-head">
                                                <button type="button" class="cal-nav" id="calPrev">&lsaquo;</button>
                                                <span class="cal-title" id="calTitle"></span>
                                                <button type="button" class="cal-nav" id="calNext">&rsaquo;</button>
                                            </div>
                                            <div class="cal-body" id="calBody"></div>
                                            <div class="cal-foot"><a href="javascript:void(0)" id="calClear">全部日期</a></div>
                                        </div>
                                    </div>"""

CAL_CSS = """
        /* ---- 日历选择器 ---- */
        .cal-wrap { position: relative; display: inline-block; }
        .cal-btn { width: 165px; text-align: left; background: #fff; cursor: pointer; }
        .cal-pop { display: none; position: absolute; z-index: 3000; top: 42px; left: 0; width: 292px;
                   background: #fff; border: 1px solid #dfeae3; border-radius: 12px;
                   box-shadow: 0 12px 30px rgba(20, 60, 40, .16); padding: 12px; }
        .cal-pop.open { display: block; }
        .cal-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
        .cal-title { font-weight: 700; color: #1b5e20; cursor: pointer; user-select: none; }
        .cal-nav { border: 0; background: #eef6f1; color: #2e7d32; width: 28px; height: 28px;
                   border-radius: 8px; cursor: pointer; font-size: 16px; line-height: 1; }
        .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; }
        .cal-wd { font-size: 11px; color: #8aa294; text-align: center; padding: 4px 0; }
        .cal-day { text-align: center; padding: 7px 0; border-radius: 8px; font-size: 13px;
                   color: #c7d3cb; cursor: not-allowed; }
        .cal-day.ok { color: #1f2d24; cursor: pointer; }
        .cal-day.ok:hover { background: #e8f5ec; }
        .cal-day.today { box-shadow: inset 0 0 0 1px #a5d6b7; }
        .cal-day.sel { background: #2e7d32; color: #fff; }
        .cal-month { text-align: center; padding: 12px 0; border-radius: 10px; cursor: pointer;
                     color: #1f2d24; font-size: 13px; }
        .cal-month:hover { background: #e8f5ec; }
        .cal-month.dis { color: #c7d3cb; cursor: not-allowed; }
        .cal-month.dis:hover { background: transparent; }
        .cal-foot { text-align: right; margin-top: 8px; }
        .cal-foot a { font-size: 12px; color: #2e7d32; }
"""

CAL_JS = """
<script>
(function () {
    var AVAILABLE = new Set({{ dates_json|safe }});
    var byMonth = {};
    AVAILABLE.forEach(function (d) {
        var k = d.slice(0, 7);
        (byMonth[k] = byMonth[k] || []).push(d);
    });

    var pop = document.getElementById('calPop');
    var body = document.getElementById('calBody');
    var title = document.getElementById('calTitle');
    var label = document.getElementById('calLabel');
    var input = document.getElementById('dateInput');
    var form = input.form;

    var now = new Date();
    var view = 'day';
    var curYear = now.getFullYear();
    var curMonth = now.getMonth() + 1;
    var selected = input.value || '';

    if (selected) {
        var p = selected.split('-');
        curYear = parseInt(p[0], 10); curMonth = parseInt(p[1], 10);
    } else {
        // 默认停在最新有数据的月份
        var keys = Object.keys(byMonth).sort();
        if (keys.length) {
            var last = keys[keys.length - 1].split('-');
            curYear = parseInt(last[0], 10); curMonth = parseInt(last[1], 10);
        }
    }

    function pad(n) { return n < 10 ? '0' + n : '' + n; }

    function render() {
        if (view === 'month') {
            title.textContent = curYear + ' 年';
            var html = '<div class="cal-grid" style="grid-template-columns:repeat(4,1fr);gap:8px;">';
            for (var m = 1; m <= 12; m++) {
                var has = !!byMonth[curYear + '-' + pad(m)];
                html += '<div class="cal-month' + (has ? '' : ' dis') + '" data-m="' + m + '">' + m + ' 月</div>';
            }
            html += '</div>';
            body.innerHTML = html;
            Array.prototype.forEach.call(body.querySelectorAll('.cal-month'), function (el) {
                el.addEventListener('click', function () {
                    if (el.classList.contains('dis')) return;
                    curMonth = parseInt(el.getAttribute('data-m'), 10);
                    view = 'day';
                    render();
                });
            });
            return;
        }

        title.textContent = curYear + ' 年 ' + curMonth + ' 月';
        var first = new Date(curYear, curMonth - 1, 1);
        var startWd = (first.getDay() + 6) % 7;      // 周一为第一列
        var days = new Date(curYear, curMonth, 0).getDate();
        var todayStr = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());

        var h = '<div class="cal-grid">';
        ['一', '二', '三', '四', '五', '六', '日'].forEach(function (w) {
            h += '<div class="cal-wd">' + w + '</div>';
        });
        for (var i = 0; i < startWd; i++) h += '<div></div>';
        for (var d = 1; d <= days; d++) {
            var ds = curYear + '-' + pad(curMonth) + '-' + pad(d);
            var cls = 'cal-day';
            if (AVAILABLE.has(ds)) cls += ' ok';
            if (ds === todayStr) cls += ' today';
            if (ds === selected) cls += ' sel';
            h += '<div class="' + cls + '" data-d="' + ds + '">' + d + '</div>';
        }
        h += '</div>';
        body.innerHTML = h;

        Array.prototype.forEach.call(body.querySelectorAll('.cal-day.ok'), function (el) {
            el.addEventListener('click', function () {
                input.value = el.getAttribute('data-d');
                label.textContent = input.value;
                pop.classList.remove('open');
                if (form) form.submit();
            });
        });
    }

    document.getElementById('calBtn').addEventListener('click', function (e) {
        e.stopPropagation();
        pop.classList.toggle('open');
        view = 'day';
        render();
    });
    title.addEventListener('click', function () { view = (view === 'day' ? 'month' : 'day'); render(); });
    document.getElementById('calPrev').addEventListener('click', function (e) {
        e.stopPropagation();
        if (view === 'day') {
            curMonth--; if (curMonth < 1) { curMonth = 12; curYear--; }
        } else { curYear--; }
        render();
    });
    document.getElementById('calNext').addEventListener('click', function (e) {
        e.stopPropagation();
        if (view === 'day') {
            curMonth++; if (curMonth > 12) { curMonth = 1; curYear++; }
        } else { curYear++; }
        render();
    });
    document.getElementById('calClear').addEventListener('click', function () {
        input.value = '';
        label.textContent = '全部日期';
        if (form) form.submit();
    });
    document.addEventListener('click', function (e) {
        if (!pop.contains(e.target) && e.target.id !== 'calBtn') pop.classList.remove('open');
    });
})();
</script>
"""

with io.open(PATH, encoding="utf-8") as f:
    html = f.read()

# 1) 替换日期下拉
pattern = re.compile(r'<select name="date".*?</select>', re.S)
assert pattern.search(html), "未找到日期下拉"
html = pattern.sub(CAL_HTML, html, count=1)

# 2) 插入 CSS（放在最后一个 </style> 前）
idx = html.rfind("</style>")
assert idx > 0
html = html[:idx] + CAL_CSS + html[idx:]

# 3) 插入 JS（放在 </body> 前）
idx = html.rfind("</body>")
assert idx > 0
html = html[:idx] + CAL_JS + html[idx:]

with io.open(PATH, "w", encoding="utf-8", newline="") as f:
    f.write(html)

print("已更新:", PATH)
print("日历 HTML/CSS/JS 已注入")
