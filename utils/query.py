import os
from pyhive import hive

conn = None
cursor = None

def get_cursor():
    global conn, cursor
    if cursor is None:
        try:
            conn = hive.Connection(host=os.environ.get('HIVE_HOST', 'localhost'), port=int(os.environ.get('HIVE_PORT', '10000')), username=os.environ.get('HIVE_USERNAME', 'hadoop'), password=os.environ.get('HIVE_PASSWORD', ''))
            cursor = conn.cursor()
        except Exception as e:
            # Hive 服务未启动或无法连接时降级，不阻断系统启动
            return None
    return cursor

def querys(sql, params, type='no_select'):
    cur = get_cursor()
    if cur is None:
        return []
    params = tuple(params)
    try:
        cur.execute(sql, params)
        if type != 'no_select':
            data_list = cur.fetchall()
            return data_list
        else:
            return '数据库语句执行成功'
    except Exception as e:
        print(f"Hive 查询执行失败: {e}")
        return []

# data = querys('select * from vegetabletable',[],'select')
# print(data[0])