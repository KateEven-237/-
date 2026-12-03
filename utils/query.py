import os
import time

# ---------------------------------------------------------------------------
# Spark 计算结果同时写入 Hive 和 MySQL(bigdata)。
# Web 端默认查 MySQL 服务层：3 GB 的虚拟机上 HiveServer2 跑聚合很慢，
# 而 MySQL 里已经是 Spark 算好的同一批表，查询快且稳定。
# 想改回查 Hive：set SERVING_BACKEND=hive
# ---------------------------------------------------------------------------
BACKEND = os.environ.get("SERVING_BACKEND", "mysql").lower()

HIVE_HOST = os.environ.get("HIVE_HOST", "node1")
HIVE_PORT = int(os.environ.get("HIVE_PORT", "10000"))
HIVE_USER = os.environ.get("HIVE_USER", "hadoop")

BIGDATA_DB = {
    "host": os.environ.get("BIGDATA_DB_HOST", "192.168.88.101"),
    "port": int(os.environ.get("BIGDATA_DB_PORT", "3306")),
    "user": os.environ.get("BIGDATA_DB_USER", "root"),
    "password": os.environ.get("BIGDATA_DB_PASSWORD", "root"),
    "database": os.environ.get("BIGDATA_DB_NAME", "bigdata"),
    "charset": "utf8mb4",
}

conn = None
cursor = None

# Hive 不可用时（离线演示环境常见）做快速失败，避免每个查询都重新解析 node1 而拖慢页面
_HIVE_RETRY_SECONDS = 300
_hive_down_until = 0.0
_hive_error_reported = False

_my_conn = None
_my_cursor = None


def get_cursor():
    """Hive 游标（仅 SERVING_BACKEND=hive 时使用）。"""
    global conn, cursor, _hive_down_until, _hive_error_reported
    if cursor is None:
        if time.time() < _hive_down_until:
            return None
        try:
            from pyhive import hive
            conn = hive.Connection(host=HIVE_HOST, port=HIVE_PORT, username=HIVE_USER)
            cursor = conn.cursor()
        except Exception as e:
            # Hive 服务未启动或无法连接时降级，不阻断系统启动
            _hive_down_until = time.time() + _HIVE_RETRY_SECONDS
            if not _hive_error_reported:
                _hive_error_reported = True
                print("Hive 不可用（%s），已降级为本地数据，%d 秒内不再重试" % (e, _HIVE_RETRY_SECONDS))
            return None
    return cursor


def _get_mysql_cursor():
    """MySQL(bigdata) 游标，结果与 PyHive 一样是元组，方便原代码按位置取值。"""
    global _my_conn, _my_cursor
    if _my_cursor is None:
        import pymysql
        _my_conn = pymysql.connect(**BIGDATA_DB)
        _my_cursor = _my_conn.cursor()
    return _my_cursor


def _reset_mysql():
    global _my_conn, _my_cursor
    try:
        if _my_conn:
            _my_conn.close()
    except Exception:
        pass
    _my_conn = None
    _my_cursor = None


def querys(sql, params, type='no_select'):
    params = tuple(params or ())

    if BACKEND == "hive":
        cur = get_cursor()
        if cur is None:
            return []
        try:
            cur.execute(sql, params)
            return cur.fetchall() if type != 'no_select' else '数据库语句执行成功'
        except Exception as e:
            print("Hive 查询执行失败: %s" % e)
            return []

    # 默认：查 Spark 写入 MySQL 的结果表
    try:
        cur = _get_mysql_cursor()
        if params:
            cur.execute(sql, params)
        else:
            cur.execute(sql)
        return cur.fetchall() if type != 'no_select' else '数据库语句执行成功'
    except Exception as e:
        print("MySQL(bigdata) 查询失败: %s" % e)
        _reset_mysql()
        return []


# data = querys('select * from vegetabletable',[],'select')
# print(data[0])
