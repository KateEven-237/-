# comprehensive_driver_test.py
import os
import sys
from pyspark.sql import SparkSession

print("=== 全面的驱动测试 ===")

# 方法1：通过环境变量
MYSQL_DRIVER_PATH = "/tmp/mysql-connector-java.jar"
os.environ['PYSPARK_SUBMIT_ARGS'] = f'--jars {MYSQL_DRIVER_PATH} pyspark-shell'

print(f"驱动文件: {MYSQL_DRIVER_PATH}")
print(f"文件存在: {os.path.exists(MYSQL_DRIVER_PATH)}")
print(f"文件大小: {os.path.getsize(MYSQL_DRIVER_PATH)} bytes")

try:
    # 创建 SparkSession 并配置驱动
    spark = SparkSession.builder \
        .appName("DriverTest") \
        .master("local[*]") \
        .config("spark.jars", MYSQL_DRIVER_PATH) \
        .config("spark.driver.extraClassPath", MYSQL_DRIVER_PATH) \
        .config("spark.executor.extraClassPath", MYSQL_DRIVER_PATH) \
        .getOrCreate()

    print("✅ SparkSession 创建成功")

    # 测试驱动类加载
    try:
        driver_class = spark.sparkContext._jvm.java.lang.Class.forName("com.mysql.cj.jdbc.Driver")
        print("✅ MySQL 驱动类加载成功 (com.mysql.cj.jdbc.Driver)")
    except Exception as e:
        print(f"❌ 新驱动类加载失败: {e}")
        try:
            driver_class = spark.sparkContext._jvm.java.lang.Class.forName("com.mysql.jdbc.Driver")
            print("✅ MySQL 驱动类加载成功 (com.mysql.jdbc.Driver)")
        except Exception as e2:
            print(f"❌ 旧驱动类也加载失败: {e2}")

    # 创建测试数据
    data = [("测试", 1), ("数据", 2)]
    df = spark.createDataFrame(data, ["name", "value"])
    print("✅ 测试数据创建成功")

    # 测试数据库写入
    print("测试数据库写入...")
    try:
        df.write.mode("overwrite"). \
            format("jdbc"). \
            option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
            option("dbtable", "driver_test_table"). \
            option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
            option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
            option("driver", "com.mysql.cj.jdbc.Driver"). \
            save()
        print("✅ 数据库写入成功")
    except Exception as e:
        print(f"❌ 数据库写入失败: {e}")

    spark.stop()

except Exception as e:
    print(f"❌ Spark 初始化失败: {e}")
    import traceback
    traceback.print_exc()