# -*- coding: utf-8 -*-
"""抓取全部双福日报，建立「每日锚点」表 cqnync_daily。

同日两篇（价格版 + 吨位版）会合并到一行：
  top_price -> 量前十的品种与价格
  top_ton   -> 量前十的品种与吨位（仅 2017–2021 有）
"""
import json
import os
import sys
import time
from datetime import datetime

import pymysql
import requests
from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqnync_archive import DETAIL, H, list_page  # noqa: E402
from cqnync_features import parse_features  # noqa: E402

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

DDL = """
CREATE TABLE IF NOT EXISTS cqnync_daily (
  d DATE NOT NULL,
  n_varieties INT DEFAULT NULL,
  avg_arith DECIMAL(6,2) DEFAULT NULL,
  avg_weighted DECIMAL(6,2) DEFAULT NULL,
  b_le2 INT DEFAULT NULL,
  b_2_4 INT DEFAULT NULL,
  b_4_6 INT DEFAULT NULL,
  b_gt6 INT DEFAULT NULL,
  n_ge100 INT DEFAULT NULL,
  top_price TEXT,
  top_ton TEXT,
  url VARCHAR(255) DEFAULT NULL,
  updated_at DATETIME DEFAULT NULL,
  PRIMARY KEY (d)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def body(topic_id):
    r = requests.get(DETAIL % topic_id, headers=H, timeout=25)
    r.encoding = r.apparent_encoding or "utf-8"
    e = etree.HTML(r.text)
    return "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())


def main():
    delay = float(sys.argv[1]) if len(sys.argv) > 1 else 0.15
    db = pymysql.connect(**DB, autocommit=False)
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()

    agg = {}          # date -> dict
    now = datetime.now()
    done = 0

    for pi in range(0, 348):
        try:
            items = list_page(pi)
        except Exception:
            continue
        reports = [x for x in items if "双福" in x["title"] and "蔬菜" in x["title"] and x["date"]]
        if not reports:
            continue
        for it in reports:
            if it["date"] in agg and ("top_price" in agg[it["date"]] and "top_ton" in agg[it["date"]]):
                continue
            try:
                text = body(it["topic_id"])
            except Exception:
                continue
            f = parse_features(text)
            rec = agg.setdefault(it["date"], {"url": DETAIL % it["topic_id"]})
            for k in ("n_varieties", "avg_arith", "avg_weighted",
                      "b_le2", "b_2_4", "b_4_6", "b_gt6", "n_ge100"):
                if k in f and rec.get(k) is None:
                    rec[k] = f[k]
            kind = f.get("top10_kind")
            if kind == "price" and "top_price" not in rec:
                rec["top_price"] = json.dumps(f["top10"], ensure_ascii=False)
            elif kind == "ton" and "top_ton" not in rec:
                rec["top_ton"] = json.dumps(f["top10"], ensure_ascii=False)
            time.sleep(delay)
        done += 1
        if done % 20 == 0:
            print("[%s] 列表页 %d | 已收集日期 %d" % (datetime.now().strftime("%H:%M:%S"), pi, len(agg)))

    with db.cursor() as cur:
        for d, r in agg.items():
            cur.execute("""
                INSERT INTO cqnync_daily(d,n_varieties,avg_arith,avg_weighted,b_le2,b_2_4,b_4_6,b_gt6,
                                         n_ge100,top_price,top_ton,url,updated_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                  n_varieties=COALESCE(VALUES(n_varieties),n_varieties),
                  avg_arith=COALESCE(VALUES(avg_arith),avg_arith),
                  avg_weighted=COALESCE(VALUES(avg_weighted),avg_weighted),
                  b_le2=COALESCE(VALUES(b_le2),b_le2), b_2_4=COALESCE(VALUES(b_2_4),b_2_4),
                  b_4_6=COALESCE(VALUES(b_4_6),b_4_6), b_gt6=COALESCE(VALUES(b_gt6),b_gt6),
                  n_ge100=COALESCE(VALUES(n_ge100),n_ge100),
                  top_price=COALESCE(VALUES(top_price),top_price),
                  top_ton=COALESCE(VALUES(top_ton),top_ton),
                  updated_at=VALUES(updated_at)
            """, (d, r.get("n_varieties"), r.get("avg_arith"), r.get("avg_weighted"),
                  r.get("b_le2"), r.get("b_2_4"), r.get("b_4_6"), r.get("b_gt6"),
                  r.get("n_ge100"), r.get("top_price"), r.get("top_ton"), r["url"], now))
    db.commit()
    db.close()
    print("[%s] 完成：%d 个日期" % (datetime.now().strftime("%H:%M:%S"), len(agg)))


if __name__ == "__main__":
    main()
