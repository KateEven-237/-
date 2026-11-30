# -*- coding: utf-8 -*-
"""把蔬菜简览改成：服务端分页 + 服务端品类/品种筛选 + 行情日期列。"""
import io
import re

PATH = r"myApp/templates/table_live.html"

with io.open(PATH, encoding="utf-8") as f:
    h = f.read()

# ---------- 1) 品类/品种下拉改成服务端提交 ----------
old_filters = """<select id="category-select" class="form-control" style="width:130px;">
                                        <option value="">全部品类</option>
                                        {% for c in categories %}
                                        <option value="{{ c }}" {% if c == selected_category %}selected{% endif %}>{{ c }}</option>
                                        {% endfor %}
                                    </select>
                                    <select id="product-select" class="form-control" style="width:150px;">
                                        <option value="">全部品种</option>
                                    </select>
                                    <input type="hidden" name="category" id="category-hidden" value="{{ selected_category }}">"""

new_filters = """<select name="category" class="form-control" style="width:130px;" onchange="this.form.submit()">
                                        <option value="">全部品类</option>
                                        {% for c in categories %}
                                        <option value="{{ c }}" {% if c == selected_category %}selected{% endif %}>{{ c }}</option>
                                        {% endfor %}
                                    </select>
                                    <select name="product" class="form-control" style="width:150px;" onchange="this.form.submit()">
                                        <option value="">全部品种</option>
                                        {% for p in products %}
                                        <option value="{{ p }}" {% if p == selected_product %}selected{% endif %}>{{ p }}</option>
                                        {% endfor %}
                                    </select>"""

assert old_filters in h, "未找到筛选下拉块"
h = h.replace(old_filters, new_filters, 1)

# ---------- 2) 计数改成总数 ----------
h = h.replace('<span style="margin-left:auto;color:#7b8f83;font-size:12px;" id="count">{{ rows|length }} 条</span>',
              '<span style="margin-left:auto;color:#7b8f83;font-size:12px;">共 {{ total }} 条</span>', 1)

# ---------- 3) 首列改成行情日期 ----------
h = h.replace('<th style="width:110px">采集时间</th>',
              '<th style="width:110px">行情日期</th>', 1)
h = h.replace('<td class="muted">{{ r.last_seen|date:"Y-m-d" }}</td>',
              '<td class="muted">{{ r.date }}</td>', 1)

# ---------- 4) 分页条改成服务端链接 ----------
old_pager = '<div id="pager" style="display:flex;gap:6px;justify-content:flex-end;margin-top:12px;"></div>'
new_pager = """<div style="display:flex;gap:6px;justify-content:flex-end;align-items:center;margin-top:12px;flex-wrap:wrap;">
                                    <span style="color:#7b8f83;font-size:12px;margin-right:10px;">
                                        第 {{ page }} / {{ pages }} 页 · 共 {{ total }} 条
                                    </span>
                                    {% if page > 1 %}
                                    <a class="btn btn-sm btn-default" href="?{{ qs_prefix }}&page=1">首页</a>
                                    <a class="btn btn-sm btn-default" href="?{{ qs_prefix }}&page={{ page|add:"-1" }}">上一页</a>
                                    {% else %}
                                    <span class="btn btn-sm btn-default disabled">首页</span>
                                    <span class="btn btn-sm btn-default disabled">上一页</span>
                                    {% endif %}
                                    {% if page < pages %}
                                    <a class="btn btn-sm btn-default" href="?{{ qs_prefix }}&page={{ page|add:"1" }}">下一页</a>
                                    <a class="btn btn-sm btn-default" href="?{{ qs_prefix }}&page={{ pages }}">末页</a>
                                    {% else %}
                                    <span class="btn btn-sm btn-default disabled">下一页</span>
                                    <span class="btn btn-sm btn-default disabled">末页</span>
                                    {% endif %}
                                </div>"""
assert old_pager in h, "未找到分页容器"
h = h.replace(old_pager, new_pager, 1)

# ---------- 5) 移除旧的客户端分页脚本，换成当前页关键词过滤 ----------
start = h.find("<script>\n    var PAGE_SIZE")
assert start > 0, "未找到旧分页脚本"
end = h.find("</script>", start) + len("</script>")
new_js = """<script>
    // 服务端已分页，这里只做当前页的关键词过滤
    (function () {
        var kw = document.getElementById('kw');
        if (!kw) return;
        var rows = Array.prototype.slice.call(document.querySelectorAll('#tbody tr[data-key]'));
        kw.addEventListener('input', function () {
            var v = (kw.value || '').trim().toLowerCase();
            rows.forEach(function (tr) {
                var hit = (tr.getAttribute('data-key') || '').toLowerCase().indexOf(v) >= 0;
                tr.style.display = (v && !hit) ? 'none' : '';
            });
        });
    })();
</script>"""
h = h[:start] + new_js + h[end:]

with io.open(PATH, "w", encoding="utf-8", newline="") as f:
    f.write(h)

print("已更新:", PATH)
