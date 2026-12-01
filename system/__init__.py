try:  # 本机装了 mysqlclient 时直接用
    import MySQLdb  # noqa: F401
except ImportError:  # 没装则用 PyMySQL 顶替（跨平台/虚拟机环境常见）
    try:
        import pymysql

        pymysql.install_as_MySQLdb()
    except ImportError:
        pass
