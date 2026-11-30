# -*- coding: utf-8 -*-
"""回填 cqnync 历史记录的原始网页 URL（旧版采集器把 topicId 写成了 0）。

做法：逐页扫双福日报列表页，建立 日期 -> topicId 映射，再按日期更新 market_quote.url。
用法：python repair_cqnync_url.py --pages 348
"""
import argparse
import sys
import time
from datetime import datetime

sys.path.insert(0, __file__.rsplit("\\", 1)[0])

from cqnync_archive import DETAIL, db_conn, list_page  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=348)
    ap.add_argument("--delay", type=float, default=0.8)
    args = ap.parse_args()

    db = db_conn()
    mapping = {}
    for pi in range(args.pages):
        try:
            items = list_page(pi)
        except Exception as exc:
            print("列表页 %d 失败: %s" % (pi, exc))
            break
        if not items:
            break
        for it in items:
            if "双福" in it["title"] and "蔬菜" in it["title"] and it["date"]:
                mapping.setdefault(it["date"], it["topic_id"])
        if pi % 20 == 0:
            print("列表页 %d：累计日期 %d" % (pi, len(mapping)))
        time.sleep(args.delay)

    print("共建立 %d 个日期 -> topicId 映射" % len(mapping))
    updated = 0
    with db.cursor() as cur:
        for date, tid in mapping.items():
            cur.execute(
                "UPDATE market_quote SET url=%s WHERE source='cqnync' AND quote_date=%s",
                (DETAIL % tid, date),
            )
            updated += cur.rowcount
    db.commit()
    db.close()
    print("[%s] 回填完成：更新 %d 行" % (datetime.now().strftime("%H:%M:%S"), updated))


if __name__ == "__main__":
    main()
