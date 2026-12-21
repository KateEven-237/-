# -*- coding: utf-8 -*-
"""行情数据 Excel 往返：导出可编辑表格 / 改完导入数据库。

用法：
    # 1) 导出（默认重庆口径，按日期倒序）
    python tools/data_excel.py export
    python tools/data_excel.py export --scope all --days 90 --out D:\\行情.xlsx

    # 2) 在 Excel 里改完后导入（先演练，不写库）
    python tools/data_excel.py import "D:\\行情.xlsx" --dry-run

    # 3) 确认无误后正式写库
    python tools/data_excel.py import "D:\\行情.xlsx"

导入规则：
    - 唯一键 = 来源 + 品种 + 市场 + 日期；已存在则更新价格/单位/涨跌，不存在则新增
    - 价格必须在 0 ~ 1000 之间，日期格式 2026-11-29，品种 2~8 个字
    - 不合格的行会跳过并在最后列出原因
"""
import argparse
import csv
import os
import sys
from datetime import datetime

import pymysql
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

COLS = ["来源", "品种", "市场/产地", "价格", "单位", "行情日期", "涨跌"]
FIELD = {"来源": "source", "品种": "product", "市场/产地": "place",
         "价格": "price", "单位": "unit", "行情日期": "quote_date", "涨跌": "change_text"}
# 兼容英文表头
ALIAS = {"source": "source", "product": "product", "name": "product",
         "place": "place", "region": "place", "price": "price", "unit": "unit",
         "quote_date": "quote_date", "date": "quote_date", "change_text": "change_text"}

HEAD_FILL = PatternFill("solid", fgColor="1F7A4D")
HEAD_FONT = Font(bold=True, color="FFFFFF", size=11)
THIN = Side(style="thin", color="DCE7E0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def connect():
    return pymysql.connect(**DB)


def export(args):
    out = args.out or os.path.join(
        ROOT, "导出", "行情可编辑_%s.xlsx" % datetime.now().strftime("%Y%m%d_%H%M"))
    os.makedirs(os.path.dirname(out), exist_ok=True)

    where, params = [], []
    if args.scope == "cq":
        where.append("(source='cnhnb_cq' OR place LIKE '重庆%%')")
    if args.days:
        where.append("quote_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)")
        params.append(int(args.days))
    sql = ("SELECT source, product, place, price, unit, quote_date, change_text "
           "FROM market_quote %s ORDER BY quote_date DESC, product" %
           ("WHERE " + " AND ".join(where) if where else ""))

    conn = connect()
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    conn.close()

    wb = Workbook()
    ws = wb.active
    ws.title = "数据"
    ws.append(COLS)
    for r in rows:
        ws.append([r[0], r[1], r[2], float(r[3]) if r[3] is not None else None,
                   r[4] or "元/斤", r[5].strftime("%Y-%m-%d"), r[6] or ""])

    for c in range(1, len(COLS) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    widths = {"A": 12, "B": 12, "C": 26, "D": 10, "E": 10, "F": 13, "G": 10}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:G%d" % ws.max_row
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(COLS)):
        for cell in row:
            cell.border = BORDER
        row[3].number_format = "0.00"

    info = wb.create_sheet("说明")
    lines = [
        ["行情数据导入导出说明", ""],
        ["", ""],
        ["导出口径", "重庆专区" if args.scope == "cq" else "全部数据"],
        ["导出行数", len(rows)],
        ["导出时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
        ["", ""],
        ["怎么改", "直接修改「数据」表里的单元格，不要改表头文字，不要插入空行"],
        ["怎么导回", 'python tools/data_excel.py import "文件路径" --dry-run  # 先演练'],
        ["正式导回", 'python tools/data_excel.py import "文件路径"'],
        ["", ""],
        ["唯一键", "来源 + 品种 + 市场 + 日期；已存在则更新价格/单位/涨跌"],
        ["价格范围", "0 ~ 1000 元/斤，超出会被跳过"],
        ["日期格式", "2026-11-29（也可以写成 2026/11/29）"],
        ["", ""],
        ["提醒", "导入只影响数据库；要让大数据平台和图表同步，还要再跑上传脚本"],
    ]
    for row in lines:
        info.append(row)
    info.column_dimensions["A"].width = 16
    info.column_dimensions["B"].width = 74
    info["A1"].font = Font(bold=True, size=13, color="1B5E20")

    wb.save(out)
    csv_path = out.replace(".xlsx", ".csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for r in rows:
            w.writerow([r[0], r[1], r[2], r[3], r[4] or "元/斤",
                        r[5].strftime("%Y-%m-%d"), r[6] or ""])
    print("已导出 %d 行" % len(rows))
    print("  Excel: %s" % out)
    print("  CSV  : %s" % csv_path)
    return out


def _rows_from_file(path):
    """返回 [(行号, dict)]，兼容 xlsx 与 csv。"""
    if path.lower().endswith((".xlsx", ".xlsm")):
        wb = load_workbook(path, data_only=True)
        ws = wb["数据"] if "数据" in wb.sheetnames else wb.active
        rows = list(ws.iter_rows(values_only=True))
    else:
        with open(path, encoding="utf-8-sig") as f:
            rows = [tuple(r) for r in csv.reader(f)]
    if not rows:
        return [], {}

    head = [str(x).strip() if x is not None else "" for x in rows[0]]
    idx = {}
    for i, h in enumerate(head):
        key = FIELD.get(h) or ALIAS.get(h.lower())
        if key:
            idx[key] = i
    out = []
    for ln, r in enumerate(rows[1:], start=2):
        if not any(r):
            continue
        out.append((ln, {k: (r[i] if i < len(r) else None) for k, i in idx.items()}))
    return out, idx


def _parse_date(v):
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    s = str(v or "").strip().replace("/", "-").replace(".", "-")
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def do_import(args):
    path = args.file
    if not os.path.isfile(path):
        print("文件不存在:", path)
        return
    rows, idx = _rows_from_file(path)
    need = ("source", "product", "place", "price", "quote_date")
    missing = [k for k in need if k not in idx]
    if missing:
        print("表头缺少列：", missing, "（请用 export 导出的模板修改）")
        return

    print("读取 %s：%d 行数据" % (os.path.basename(path), len(rows)))
    ok, bad = [], []
    # 中文来源名 → 内部代码（导出的 Excel/CSV 里是中文，导回时要还原成代码）
    LABEL_TO_SOURCE = {
        "惠农网重庆": "cnhnb_cq", "惠农网全国": "cnhnb",
        "双福日报": "cqnync", "农业农村部": "pfsc", "重点平台": "realtime",
    }
    for ln, r in rows:
        product = str(r.get("product") or "").strip()
        place = str(r.get("place") or "").strip()
        source = str(r.get("source") or "cnhnb").strip()
        source = LABEL_TO_SOURCE.get(source, source)
        try:
            price = float(r.get("price"))
        except (TypeError, ValueError):
            price = None
        qdate = _parse_date(r.get("quote_date"))
        unit = str(r.get("unit") or "元/斤").strip() or "元/斤"
        change = str(r.get("change_text") or "").strip() or None

        if not product or len(product) > 64:
            bad.append((ln, "品种为空或过长"))
        elif not place:
            bad.append((ln, "市场/产地为空"))
        elif price is None or not (0 < price < 1000):
            bad.append((ln, "价格无效: %r" % (r.get("price"),)))
        elif not qdate:
            bad.append((ln, "日期无效: %r" % (r.get("quote_date"),)))
        else:
            ok.append((source, product, place, round(price, 2), unit, qdate, change))

    print("  合格 %d 行，跳过 %d 行" % (len(ok), len(bad)))
    if bad[:5]:
        print("  跳过示例：")
        for ln, why in bad[:5]:
            print("    第 %d 行: %s" % (ln, why))

    if args.dry_run:
        print("\n[dry-run] 未写库。去掉 --dry-run 即正式导入。")
        for r in ok[:3]:
            print("  示例:", r)
        return

    conn = connect()
    ins = upd = 0
    now = datetime.now()
    with conn.cursor() as cur:
        for (source, product, place, price, unit, qdate, change) in ok:
            cur.execute(
                "INSERT INTO market_quote(source,product,place,price,unit,change_text,"
                "quote_date,url,first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s) "
                "ON DUPLICATE KEY UPDATE price=VALUES(price), unit=VALUES(unit), "
                "change_text=VALUES(change_text), last_seen=VALUES(last_seen)",
                (source, product, place, price, unit, change, qdate, now, now))
            if cur.rowcount == 1:
                ins += 1
            elif cur.rowcount == 2:
                upd += 1
    conn.commit()

    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM market_quote")
        total = cur.fetchone()[0]
    conn.close()

    print("\n导入完成：新增 %d 行，更新 %d 行；库内现有 %d 行" % (ins, upd, total))
    print("如需同步到大数据平台，接着执行：")
    print("  venv\\Scripts\\python.exe tools\\upload_market_to_node1.py")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")

    e = sub.add_parser("export", help="导出可编辑 Excel")
    e.add_argument("--out", help="输出路径（.xlsx）")
    e.add_argument("--scope", choices=["cq", "all"], default="cq", help="口径，默认重庆")
    e.add_argument("--days", type=int, help="只导出最近 N 天")

    i = sub.add_parser("import", help="把编辑后的文件导入数据库")
    i.add_argument("file", help="xlsx 或 csv 路径")
    i.add_argument("--dry-run", action="store_true", help="只检查不写库")

    args = ap.parse_args()
    if args.cmd == "export":
        export(args)
    elif args.cmd == "import":
        do_import(args)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
