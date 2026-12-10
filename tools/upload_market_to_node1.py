# -*- coding: utf-8 -*-
"""路线 B 的一键上传：行情 CSV -> node1 -> HDFS -> sparkMarket.py 聚合。

用法：
  python tools/upload_market_to_node1.py --dry-run    # 只导出
  python tools/upload_market_to_node1.py              # 全流程
  python tools/upload_market_to_node1.py --skip-spark # 只上传
"""
import argparse
import os
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")

import django  # noqa: E402

django.setup()

import paramiko  # noqa: E402
import pymysql  # noqa: E402
from utils.liveData import classify  # noqa: E402

HOST = os.environ.get("NODE1_HOST", "192.168.88.101")
PORT = int(os.environ.get("NODE1_PORT", 22))
USER = os.environ.get("NODE1_USER", "root")
PWD = os.environ.get("NODE1_PWD", "123456")

REMOTE_DIR = "/home/hadoop/zy"
SPARK_TIMEOUT = 420

REMOTE_CSV = REMOTE_DIR + "/tempData_market.csv"
HDFS_CSV = "/user/hadoop/tempData_market.csv"
LOCAL_JOB = os.path.join(ROOT, "spark", "sparkMarket.py")

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

SPARK_ENV = (
    "export JAVA_HOME=/export/server/jdk1.8.0_361; "
    "export HADOOP_HOME=/export/server/hadoop-3.3.6; "
    "export HADOOP_CONF_DIR=/export/server/hadoop-3.3.6/etc/hadoop; "
    "export SPARK_HOME=/export/server/spark-3.2.0-bin-hadoop3.2; "
    "export PATH=$JAVA_HOME/bin:$SPARK_HOME/bin:$PATH; "
)


def _writable_path(path):
    """目标文件被 Excel/WPS 占用时，自动换一个文件名，避免整条流程中断。"""
    try:
        with open(path, "a"):
            pass
        return path
    except PermissionError:
        stem, ext = os.path.splitext(path)
        alt = "%s_%s%s" % (stem, datetime.now().strftime("%H%M%S"), ext)
        print("      ⚠ %s 被占用（可能正在 Excel/WPS 里打开），改用 %s"
              % (os.path.basename(path), os.path.basename(alt)))
        return alt


def export_csv(path):
    """导出 Spark 需要的 7 列行情 CSV。返回 (行数, 实际写入路径)。"""
    conn = pymysql.connect(**DB)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT product, place, price, unit, quote_date, source
            FROM market_quote
            WHERE (source='cnhnb_cq' OR place LIKE '重庆%%')
              AND price > 0 AND price < 100
              AND CHAR_LENGTH(product) >= 2
            ORDER BY quote_date, product
        """)
        rows = cur.fetchall()
    conn.close()
    if not rows:
        return 0, path

    path = _writable_path(path)
    import csv
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["product", "category", "place", "price", "unit", "quote_date", "source"])
        for product, place, price, unit, qdate, source in rows:
            name, cat = classify(product)
            w.writerow([product, cat, place or "", "%.2f" % float(price),
                        unit or "元/斤", qdate.strftime("%Y-%m-%d"), source])
    print("[1/5] 导出完成：%d 行，%.0f KB -> %s"
          % (len(rows), os.path.getsize(path) / 1024.0, path))
    return len(rows), path


def upload(local_csv):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, PORT, USER, PWD, timeout=15)
def upload(local_csv, use_hdfs=True):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, PORT, USER, PWD, timeout=15)
    sftp = client.open_sftp()
    sftp.put(local_csv, REMOTE_CSV)
    sftp.put(LOCAL_JOB, REMOTE_DIR + "/sparkMarket.py")
    sftp.close()
    print("[2/5] 已上传 CSV 和 sparkMarket.py 到 node1")

    _, out, _ = client.exec_command(
        "chown hadoop:hadoop %s %s && ls -lh %s"
        % (REMOTE_CSV, REMOTE_DIR + "/sparkMarket.py", REMOTE_CSV), timeout=60)
    print("      " + out.read().decode("utf-8", "replace").strip())

    if not use_hdfs:
        print("[3/5] 跳过 HDFS 写入（--fast 模式，Spark 直接读本地文件）")
        client.close()
        return

    _, out, err = client.exec_command(
        "su - hadoop -c 'hdfs dfs -put -f %s %s && hdfs dfs -ls -h %s'"
        % (REMOTE_CSV, HDFS_CSV, HDFS_CSV), timeout=300)
    print("[3/5] HDFS 写入：\n" + out.read().decode("utf-8", "replace").strip())
    e = err.read().decode("utf-8", "replace").strip()
    if e:
        print("      stderr:", e[:300])
    client.close()


def run_spark(use_hdfs=True):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, PORT, USER, PWD, timeout=15)

    # --fast 时让作业直接读 node1 本地 CSV，省一次 HDFS 读取
    env_extra = "" if use_hdfs else \
        "export MARKET_CSV=file://%s; " % REMOTE_CSV

    # 用 timeout 包一层：Spark 偶尔在写完表后卡在退出阶段，
    # 只要日志里出现「全部完成」就算成功，不让调用方干等。
    log = "/tmp/sparkMarket.log"
    cmd = ("su - hadoop -c '%s%scd %s && timeout %d spark-submit --master local[1] "
           "--driver-memory 1500m sparkMarket.py > %s 2>&1; echo EXIT=$?; tail -25 %s'"
           % (SPARK_ENV, env_extra, REMOTE_DIR, SPARK_TIMEOUT, log, log))
    print("[4/5] 运行 sparkMarket.py（通常 1~2 分钟，最多等 %d 秒）…" % SPARK_TIMEOUT)
    _, out, _ = client.exec_command(cmd, timeout=SPARK_TIMEOUT + 120)
    text = out.read().decode("utf-8", "replace")
    done = "全部完成" in text
    print(text[-1200:] if text else "(无输出)")
    if not done:
        print("      ⚠ 日志里没有看到「全部完成」，可能存在未完成的分区")
    else:
        print("      ✓ 作业已产出数据（即使进程仍被 timeout 收尾，表也已写完）")

    _, out, _ = client.exec_command(
        "mysql -uroot -proot -N -e \"SELECT 'market_daily',COUNT(*) FROM bigdata.market_daily "
        "UNION ALL SELECT 'market_month',COUNT(*) FROM bigdata.market_month "
        "UNION ALL SELECT 'market_top',COUNT(*) FROM bigdata.market_top\" 2>/dev/null", timeout=90)
    print("[5/5] 结果表行数：")
    print(out.read().decode("utf-8", "replace").strip())
    client.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-spark", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "spark", "tempData_market.csv"))
    ap.add_argument("--input", metavar="CSV",
                    help="直接用指定 CSV 上传（跳过从数据库导出），用于上传手工修改的文件")
    ap.add_argument("--fast", action="store_true",
                    help="跳过 HDFS 写入，Spark 直接读 node1 本地 CSV（更快）")
    args = ap.parse_args()

    T0 = time.time()

    def el():
        return "%.1fs" % (time.time() - T0)

    if args.input:
        if not os.path.isfile(args.input):
            print("文件不存在:", args.input)
            return
        args.out = args.input
        with open(args.input, encoding="utf-8-sig") as f:
            n = max(0, sum(1 for _ in f) - 1)
        print("[1/5] 使用指定文件：%s（%d 行，跳过数据库导出）　累计 %s" % (args.input, n, el()))
        if n == 0:
            print("文件里没有数据行")
            return
    else:
        n, actual = export_csv(args.out)
        args.out = actual
        if n == 0:
            print("没有可导出的数据")
            return
        print("      累计 %s" % el())
    if args.dry_run:
        print("dry-run：未上传")
        return
    upload(args.out, use_hdfs=not args.fast)
    print("      累计 %s" % el())
    if args.skip_spark:
        print("--skip-spark：未运行作业")
        return
    run_spark(use_hdfs=not args.fast)
    print("\n完成：%s（总耗时 %s）" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), el()))


if __name__ == "__main__":
    main()
