# -*- coding: utf-8 -*-
"""把销量数据（真实吨位 + 推算吨位）上传到大数据平台并聚合。

用法：
  python tools/upload_volume_to_node1.py --dry-run
  python tools/upload_volume_to_node1.py
"""
import argparse
import os
import sys
from datetime import datetime

import paramiko
import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST, PORT, USER, PWD = "192.168.88.101", 22, "root", "123456"
REMOTE = "/home/hadoop/zy"
LOCAL_JOB = os.path.join(ROOT, "spark", "sparkVolume.py")
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

SPARK_ENV = (
    "export JAVA_HOME=/export/server/jdk1.8.0_361; "
    "export HADOOP_HOME=/export/server/hadoop-3.3.6; "
    "export HADOOP_CONF_DIR=/export/server/hadoop-3.3.6/etc/hadoop; "
    "export SPARK_HOME=/export/server/spark-3.2.0-bin-hadoop3.2; "
    "export PATH=$JAVA_HOME/bin:$SPARK_HOME/bin:$PATH; "
)


def export_csv(path):
    conn = pymysql.connect(**DB)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT product, quote_date, DATE_FORMAT(quote_date,'%Y-%m'), volume_ton, 'real'
            FROM market_volume_ton
            UNION ALL
            SELECT product, quote_date, DATE_FORMAT(quote_date,'%Y-%m'), ton_est, 'est'
            FROM market_volume_est
        """)
        rows = cur.fetchall()
    conn.close()

    import csv
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["product", "quote_date", "ym", "volume_ton", "kind"])
        for p, d, ym, v, k in rows:
            if v is None:
                continue
            w.writerow([p, d.strftime("%Y-%m-%d"), ym, "%.1f" % float(v), k])
    print("[1/4] 导出 %d 行 -> %s (%.0f KB)"
          % (len(rows), path, os.path.getsize(path) / 1024.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "spark", "tempData_volume.csv"))
    args = ap.parse_args()

    export_csv(args.out)
    if args.dry_run:
        print("dry-run：未上传")
        return

    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, PORT, USER, PWD, timeout=15)
    sftp = c.open_sftp()
    sftp.put(args.out, REMOTE + "/tempData_volume.csv")
    sftp.put(LOCAL_JOB, REMOTE + "/sparkVolume.py")
    sftp.close()
    print("[2/4] 已上传 CSV 和 sparkVolume.py")

    _, o, _ = c.exec_command(
        "chown hadoop:hadoop %s/tempData_volume.csv %s/sparkVolume.py && "
        "su - hadoop -c 'hdfs dfs -put -f %s/tempData_volume.csv /user/hadoop/tempData_volume.csv "
        "&& hdfs dfs -ls -h /user/hadoop/tempData_volume.csv'"
        % (REMOTE, REMOTE, REMOTE), timeout=300)
    print("[3/4] HDFS：\n" + o.read().decode("utf-8", "replace").strip())

    cmd = ("su - hadoop -c '%scd %s && spark-submit --master local[2] "
           "--driver-memory 1500m sparkVolume.py 2>&1 | tail -15'" % (SPARK_ENV, REMOTE))
    print("[4/4] 运行 sparkVolume.py …")
    _, o, _ = c.exec_command(cmd, timeout=1800)
    print(o.read().decode("utf-8", "replace")[-1200:])

    _, o, _ = c.exec_command(
        "mysql -uroot -proot -N -e \"SELECT 'month',COUNT(*) FROM bigdata.market_volume_month "
        "UNION ALL SELECT 'year',COUNT(*) FROM bigdata.market_volume_year "
        "UNION ALL SELECT 'total',COUNT(*) FROM bigdata.market_volume_total\" 2>/dev/null", timeout=60)
    print("结果表：\n" + o.read().decode("utf-8", "replace").strip())
    c.close()
    print("\n完成：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


if __name__ == "__main__":
    main()
