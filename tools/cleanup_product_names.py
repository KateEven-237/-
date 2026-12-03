# -*- coding: utf-8 -*-
"""品种名清洗：合并同物异名、删除解析垃圾行。

用法：
  python tools/cleanup_product_names.py --dry-run
  python tools/cleanup_product_names.py
"""
import argparse

import pymysql

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

# 同物异名 -> 标准名
MERGE = {
    "西红柿": "番茄",
    "菜花": "花菜",
    "尖椒": "青椒",
    "黄秧白": "大白菜",
    "白菜": "大白菜",
    "瓢白": "瓢儿白",
    "西兰花菜": "西兰花",
    "红头葱": "红头火葱",
    "土豆": "土豆",          # 保持原名（库里主流叫土豆）
}

# 解析产生的垃圾行（不是品种）
JUNK = ["e", "白", "莲花白均为", "苦大蒜", "红头葱"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = pymysql.connect(**DB, autocommit=False)
    total_moved = total_dup = total_junk = 0

    with conn.cursor() as cur:
        print("=== 同物异名合并 ===")
        for alias, canon in MERGE.items():
            if alias == canon:
                continue
            cur.execute("SELECT COUNT(*) FROM market_quote WHERE product=%s", (alias,))
            n_alias = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM market_quote WHERE product=%s", (canon,))
            n_canon = cur.fetchone()[0]
            if n_alias == 0:
                continue
            print("  %-6s -> %-6s  别名 %4d 行, 标准名 %5d 行" % (alias, canon, n_alias, n_canon))

            # 先删掉合并后会冲突的行（同一 source+place+date）
            cur.execute("""
                DELETE a FROM market_quote a
                JOIN market_quote b
                  ON b.source=a.source AND b.place=a.place AND b.quote_date=a.quote_date
                 AND b.product=%s
                WHERE a.product=%s
            """, (canon, alias))
            dup = cur.rowcount
            total_dup += dup
            cur.execute("UPDATE market_quote SET product=%s WHERE product=%s", (canon, alias))
            moved = cur.rowcount
            total_moved += moved
            print("     移动 %d 行，丢弃重复 %d 行" % (moved, dup))

        print("\n=== 删除解析垃圾 ===")
        for j in JUNK:
            cur.execute("SELECT COUNT(*) FROM market_quote WHERE product=%s", (j,))
            n = cur.fetchone()[0]
            if not n:
                continue
            # 只删那些明显不像品种的短名/异常名
            print("  %-10s %3d 行 -> 删除" % (j, n))
            if not args.dry_run:
                cur.execute("DELETE FROM market_quote WHERE product=%s", (j,))
            total_junk += n

    if args.dry_run:
        conn.rollback()
        print("\n[dry-run] 未提交。预计移动 %d 行、删重复 %d 行、删垃圾 %d 行"
              % (total_moved, total_dup, total_junk))
    else:
        conn.commit()
        print("\n已提交：移动 %d 行、删重复 %d 行、删垃圾 %d 行"
              % (total_moved, total_dup, total_junk))
    conn.close()


if __name__ == "__main__":
    main()
