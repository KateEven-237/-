# -*- coding: utf-8 -*-
"""整套备份：node1 项目代码 + node1 bigdata 库 + 本机 noveldata 库。

产物统一放在 D:\zhiyunzhinong\backup\ 下，带时间戳。
"""
import datetime
import os
import subprocess

import paramiko
import pymysql

HOST, USER, PWD = "192.168.88.101", "root", "123456"
STAMP = datetime.datetime.now().strftime("%Y%m%d_%H%M")
OUT = r"D:\zhiyunzhinong\backup"
os.makedirs(OUT, exist_ok=True)

cli = paramiko.SSHClient()
cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
cli.connect(HOST, username=USER, password=PWD, timeout=20)


def run(cmd, timeout=900):
    _i, o, e = cli.exec_command(cmd, timeout=timeout)
    out = o.read().decode("utf-8", "replace").strip()
    err = e.read().decode("utf-8", "replace").strip()
    return out, err


print("=== 1. node1 项目代码打包 ===")
remote_tar = "/home/hadoop/zy/backup/zhiyunzhinong_%s.tar.gz" % STAMP
run("mkdir -p /home/hadoop/zy/backup")
out, err = run("cd /home/hadoop/zy && tar -czf %s zhiyunzhinong && ls -lh %s"
               % (remote_tar, remote_tar))
print("   ", out or err)

print("=== 2. node1 bigdata 库导出 ===")
remote_sql = "/home/hadoop/zy/backup/bigdata_%s.sql.gz" % STAMP
out, err = run("mysqldump -uroot -proot --single-transaction --quick bigdata "
               "2>/dev/null | gzip > %s && ls -lh %s" % (remote_sql, remote_sql))
print("   ", out or err)

print("=== 3. 拉回本地 backup 目录 ===")
sftp = cli.open_sftp()
for rp, name in [(remote_tar, "node1_项目代码_%s.tar.gz" % STAMP),
                 (remote_sql, "node1_bigdata_%s.sql.gz" % STAMP)]:
    lp = os.path.join(OUT, name)
    sftp.get(rp, lp)
    print("    %-42s %6.1f MB" % (name, os.path.getsize(lp) / 1024 / 1024))
sftp.close()

print("=== 4. 本机 noveldata 库导出 ===")
try:
    conn = pymysql.connect(host="127.0.0.1", user="root", password="217291",
                           database="noveldata", charset="utf8mb4")
    tables = []
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        tables = [r[0] for r in cur.fetchall()]
    conn.close()
    print("    表：%s" % "、".join(tables))

    sql_path = os.path.join(OUT, "本机_noveldata_%s.sql" % STAMP)
    # 无 mysqldump，用 Python 导出建表 + 数据的简化版本
    import io
    conn = pymysql.connect(host="127.0.0.1", user="root", password="217291",
                           database="noveldata", charset="utf8mb4")
    total = 0
    with io.open(sql_path, "w", encoding="utf-8") as f:
        f.write("-- noveldata backup %s\nSET NAMES utf8mb4;\n\n" % STAMP)
        with conn.cursor() as cur:
            for t in tables:
                cur.execute("SHOW CREATE TABLE `%s`" % t)
                ddl = cur.fetchone()[1]
                f.write("DROP TABLE IF EXISTS `%s`;\n%s;\n\n" % (t, ddl))
                cur.execute("SELECT COUNT(*) FROM `%s`" % t)
                n = cur.fetchone()[0]
                if n == 0:
                    continue
                cur.execute("SELECT * FROM `%s`" % t)
                cols = [d[0] for d in cur.description]
                batch = []
                for row in cur:
                    vals = []
                    for v in row:
                        if v is None:
                            vals.append("NULL")
                        elif isinstance(v, (int, float)):
                            vals.append(str(v))
                        else:
                            s = str(v).replace("\\", "\\\\").replace("'", "\\'")
                            vals.append("'%s'" % s)
                    batch.append("(%s)" % ",".join(vals))
                    if len(batch) >= 500:
                        f.write("INSERT INTO `%s` (%s) VALUES\n%s;\n"
                                % (t, ",".join("`%s`" % c for c in cols), ",\n".join(batch)))
                        batch = []
                if batch:
                    f.write("INSERT INTO `%s` (%s) VALUES\n%s;\n"
                            % (t, ",".join("`%s`" % c for c in cols), ",\n".join(batch)))
                f.write("\n")
                total += n
    conn.close()
    print("    已导出 %d 行 -> %s（%.1f MB）"
          % (total, os.path.basename(sql_path), os.path.getsize(sql_path) / 1024 / 1024))
except Exception as exc:
    print("    本机导出失败：%s" % exc)

cli.close()
print("\n=== 备份文件清单（本地 %s）===" % OUT)
for f in sorted(os.listdir(OUT), reverse=True)[:8]:
    p = os.path.join(OUT, f)
    print("  %-46s %7.1f MB" % (f, os.path.getsize(p) / 1024 / 1024))
print("\n=== node1 备份目录 ===")
cli2 = paramiko.SSHClient()
cli2.set_missing_host_key_policy(paramiko.AutoAddPolicy())
cli2.connect(HOST, username=USER, password=PWD, timeout=20)
_i, o, _e = cli2.exec_command("ls -lh /home/hadoop/zy/backup | tail -6; df -h / | tail -1")
print(o.read().decode())
cli2.close()
