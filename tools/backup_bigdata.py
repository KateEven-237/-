# -*- coding: utf-8 -*-
"""备份 / 恢复 node1 上的 bigdata 数据库。

用途：在用旧链路（upload_to_node1.py -> sparkFir -> sparkAna）覆盖
`vegetabletable` 和 13 张 vendor 汇总表之前，先留一份存档。

用法：
    python tools/backup_bigdata.py                # 备份到 backup/ 目录
    python tools/backup_bigdata.py --list         # 看有哪些备份
    python tools/backup_bigdata.py --restore backup/bigdata_20261203_1330.sql
"""
import argparse
import os
import sys
from datetime import datetime

import paramiko

HOST, PORT, USER, PWD = "192.168.88.101", 22, "root", "123456"
REMOTE_DIR = "/tmp/zyn_backup"
DB_NAME = "bigdata"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_DIR = os.path.join(ROOT, "backup")


def connect():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, PORT, USER, PWD, timeout=15)
    return c


def run(c, cmd, timeout=900):
    _, out, err = c.exec_command(cmd, timeout=timeout)
    o = out.read().decode("utf-8", "replace")
    e = err.read().decode("utf-8", "replace")
    return o, e


def backup():
    os.makedirs(LOCAL_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    remote_sql = "%s/bigdata_%s.sql" % (REMOTE_DIR, stamp)
    local_sql = os.path.join(LOCAL_DIR, "bigdata_%s.sql" % stamp)

    c = connect()
    print("[1/4] 在虚拟机导出 %s …" % DB_NAME)
    run(c, "mkdir -p %s" % REMOTE_DIR)
    out, err = run(c, "mysqldump -uroot -proot --single-transaction --quick "
                      "--default-character-set=utf8mb4 %s > %s && echo OK"
                   % (DB_NAME, remote_sql))
    if "OK" not in out:
        print("导出失败:", (err or out)[:400])
        c.close()
        return None

    out, _ = run(c, "ls -l %s | awk '{print $5}'" % remote_sql)
    size = int(out.strip() or 0)
    print("      导出文件 %.1f MB" % (size / 1024.0 / 1024.0))

    print("[2/4] 传回本地 %s …" % local_sql)
    sftp = c.open_sftp()
    sftp.get(remote_sql, local_sql)
    sftp.close()

    print("[3/4] 记录表清单 …")
    out, _ = run(c, "mysql -uroot -proot -N -e \"SELECT table_name, table_rows "
                    "FROM information_schema.tables WHERE table_schema='%s' "
                    "ORDER BY table_name\" 2>/dev/null" % DB_NAME)
    manifest = local_sql.replace(".sql", "_tables.txt")
    with open(manifest, "w", encoding="utf-8") as f:
        f.write(out)
    n_tables = len([x for x in out.splitlines() if x.strip()])
    print("      共 %d 张表，清单写入 %s" % (n_tables, os.path.basename(manifest)))

    run(c, "rm -f %s" % remote_sql)
    c.close()
    print("[4/4] 完成：%s" % local_sql)
    return local_sql


def restore(path):
    if not os.path.isfile(path):
        print("文件不存在:", path)
        return
    size = os.path.getsize(path) / 1024.0 / 1024.0
    print("[1/3] 上传 %s (%.1f MB) …" % (os.path.basename(path), size))
    c = connect()
    run(c, "mkdir -p %s" % REMOTE_DIR)
    remote = "%s/restore.sql" % REMOTE_DIR
    sftp = c.open_sftp()
    sftp.put(path, remote)
    sftp.close()

    print("[2/3] 导入 %s …" % DB_NAME)
    out, err = run(c, "mysql -uroot -proot --default-character-set=utf8mb4 %s < %s && echo OK"
                   % (DB_NAME, remote))
    ok = "OK" in out
    print("      结果:", "成功" if ok else (err or out)[:300])

    if ok:
        print("[3/3] 校验行数 …")
        out, _ = run(c, "mysql -uroot -proot -N -e \"SELECT COUNT(*) FROM information_schema.tables "
                        "WHERE table_schema='%s'\" 2>/dev/null" % DB_NAME)
        print("      %s 现有 %s 张表" % (DB_NAME, out.strip()))
    run(c, "rm -f %s" % remote)
    c.close()


def list_backups():
    if not os.path.isdir(LOCAL_DIR):
        print("还没有备份目录：%s" % LOCAL_DIR)
        return
    files = sorted(f for f in os.listdir(LOCAL_DIR) if f.endswith(".sql"))
    if not files:
        print("备份目录是空的：%s" % LOCAL_DIR)
        return
    print("本地备份（%s）：" % LOCAL_DIR)
    for f in files:
        p = os.path.join(LOCAL_DIR, f)
        print("  %-34s %6.1f MB" % (f, os.path.getsize(p) / 1024.0 / 1024.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--restore", metavar="SQL", help="从指定 .sql 恢复")
    ap.add_argument("--list", action="store_true", help="列出本地备份")
    args = ap.parse_args()

    if args.list:
        list_backups()
    elif args.restore:
        restore(args.restore)
    else:
        path = backup()
        if path:
            print("\n提示：用旧链路前先执行本脚本；出问题可这样回滚：")
            print("  venv\\Scripts\\python.exe tools\\backup_bigdata.py --restore \"%s\"" % path)


if __name__ == "__main__":
    main()
