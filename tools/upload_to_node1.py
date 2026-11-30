# -*- coding: utf-8 -*-
"""一键把本地行情数据上传到大数据平台（node1）并跑 Spark。

流程：
  1. 从 MySQL noveldata.market_quote 导出成 Spark 需要的 15 列 CSV
  2. SFTP 上传到 node1:/home/hadoop/zy/tempData.csv
  3. hdfs dfs -put 推到 /user/hadoop/tempData.csv
  4. spark-submit sparkFir.py（建 vegetabletable：写 MySQL bigdata + Hive）
  5. spark-submit sparkAna.py（生成 14 张聚合表）
  6. 校验 MySQL bigdata 的表行数

用法：
  python tools/upload_to_node1.py --dry-run     # 只导出，不上传
  python tools/upload_to_node1.py               # 全流程
  python tools/upload_to_node1.py --skip-spark  # 只上传，不跑 Spark
"""
import argparse
import io
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")

import django  # noqa: E402

django.setup()

import paramiko  # noqa: E402
import pymysql  # noqa: E402

HOST = os.environ.get("NODE1_HOST", "192.168.88.101")
PORT = int(os.environ.get("NODE1_PORT", 22))
USER = os.environ.get("NODE1_USER", "root")
PWD = os.environ.get("NODE1_PWD", "123456")

REMOTE_DIR = "/home/hadoop/zy"
REMOTE_CSV = REMOTE_DIR + "/tempData.csv"
HDFS_CSV = "/user/hadoop/tempData.csv"

DB = {
    "host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
    "database": "noveldata", "charset": "utf8mb4",
}

# Spark 侧 schema 顺序（sparkFir.py）
COLUMNS = ["company", "img", "title", "minPrice", "maxPrice", "startNum",
           "province", "address", "hotNum", "askNum", "dealNum", "comNum",
           "repurchNum", "buyPrice", "buyPeople"]

SPARK_ENV = (
    "export JAVA_HOME=/export/server/jdk1.8.0_361; "
    "export HADOOP_HOME=/export/server/hadoop-3.3.6; "
    "export HADOOP_CONF_DIR=/export/server/hadoop-3.3.6/etc/hadoop; "
    "export SPARK_HOME=/export/server/spark-3.2.0-bin-hadoop3.2; "
    "export PATH=$JAVA_HOME/bin:$SPARK_HOME/bin:$PATH; "
)


def export_csv(path, days=None):
    """把重庆行情导出成 Spark 需要的 15 列 CSV。"""
    conn = pymysql.connect(**DB)
    sql = """
        SELECT product, place, price, quote_date
        FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%%')
          AND price > 0 AND price < 100
          AND CHAR_LENGTH(product) >= 2
    """
    params = []
    if days:
        sql += " AND quote_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)"
        params.append(days)
    sql += " ORDER BY quote_date, product"

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    conn.close()

    with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(",".join(COLUMNS) + "\n")
        for product, place, price, qdate in rows:
            price = float(price or 0)
            province = "重庆市" if "重庆" in (place or "") else (place or "")
            vals = [
                "", "", product,             # company, img, title
                f"{price:.2f}", f"{price:.2f}", "1",   # minPrice, maxPrice, startNum
                province, place or "",       # province, address
                "0", "0", "0", "0",          # hotNum, askNum, dealNum, comNum
                "0", "0", "0",               # repurchNum, buyPrice, buyPeople
            ]
            f.write(",".join('"%s"' % str(v).replace('"', '""') for v in vals) + "\n")
    size = os.path.getsize(path) / 1024.0
    print("[1/5] 导出完成：%d 行，%.0f KB -> %s" % (len(rows), size, path))
    return len(rows)


def upload(local_path):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, PORT, USER, PWD, timeout=15)
    sftp = client.open_sftp()
    sftp.put(local_path, REMOTE_CSV)
    sftp.close()
    print("[2/5] 已上传到 node1：%s" % REMOTE_CSV)

    stdin, stdout, stderr = client.exec_command(
        "chown hadoop:hadoop %s && ls -lh %s" % (REMOTE_CSV, REMOTE_CSV), timeout=60)
    print("      " + stdout.read().decode("utf-8", "replace").strip())

    _, out, err = client.exec_command(
        "su - hadoop -c 'hdfs dfs -put -f %s %s && hdfs dfs -ls %s'"
        % (REMOTE_CSV, HDFS_CSV, HDFS_CSV), timeout=180)
    print("[3/5] HDFS 写入：\n" + out.read().decode("utf-8", "replace").strip())
    e = err.read().decode("utf-8", "replace").strip()
    if e:
        print("      stderr:", e[:300])
    client.close()


def run_spark(skip):
    if skip:
        print("[4/5] 跳过 Spark（--skip-spark）")
        return
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, PORT, USER, PWD, timeout=15)

    for idx, script in enumerate(("sparkFir.py", "sparkAna.py"), 4):
        cmd = ("su - hadoop -c '%scd %s && spark-submit --master local[2] "
               "--driver-memory 1500m %s 2>&1 | tail -25'"
               % (SPARK_ENV, REMOTE_DIR, script))
        print("[%d/5] 运行 %s（可能需要几分钟）…" % (idx, script))
        _, out, err = client.exec_command(cmd, timeout=1800)
        text = out.read().decode("utf-8", "replace")
        print(text[-1200:] if text else "(无输出)")

    _, out, _ = client.exec_command(
        "mysql -uroot -proot -N -e \"SELECT COUNT(*) FROM bigdata.vegetabletable\" 2>/dev/null", timeout=60)
    print("[5/5] bigdata.vegetabletable 行数：",
          out.read().decode("utf-8", "replace").strip() or "(查询失败)")
    client.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只导出 CSV，不上传")
    ap.add_argument("--skip-spark", action="store_true", help="只上传，不跑 Spark")
    ap.add_argument("--days", type=int, default=None, help="只导出最近 N 天")
    ap.add_argument("--out", default=os.path.join(ROOT, "spark", "tempData.csv"))
    args = ap.parse_args()

    n = export_csv(args.out, args.days)
    if n == 0:
        print("没有可导出的数据，已退出")
        return
    if args.dry_run:
        print("dry-run：到此为止（未上传）")
        return
    upload(args.out)
    run_spark(args.skip_spark)
    print("\n完成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


if __name__ == "__main__":
    main()
