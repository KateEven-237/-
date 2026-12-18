# -*- coding: utf-8 -*-
"""行情数据的 Spark 聚合作业（路线 B）。

输入：HDFS /user/hadoop/tempData_market.csv
      列：product, category, place, price, unit, quote_date, source
输出（同时写 MySQL bigdata 和 Hive）：
      market_daily     每日每品种：均价/最低/最高/条数/市场数
      market_month     每月每品种：均价/最低/最高/覆盖天数/条数
      market_band      价格区间分布
      market_top       品种排行（按覆盖天数）
      market_place     市场/产地维度
      market_category  品类维度

运行：
  spark-submit --master local[2] --driver-memory 1500m sparkMarket.py
"""
import os
import sys
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (DoubleType, StringType, StructField, StructType)

CSV = os.environ.get("MARKET_CSV", "hdfs://node1:8020/user/hadoop/tempData_market.csv")
URL = ("jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true"
       "&characterEncoding=UTF-8&connectionCollation=utf8mb4_general_ci"
       "&rewriteBatchedStatements=true&useServerPrepStmts=false")
PROPS = {"user": "root", "password": "root", "driver": "com.mysql.cj.jdbc.Driver"}

schema = StructType([
    StructField("product", StringType(), True),
    StructField("category", StringType(), True),
    StructField("place", StringType(), True),
    StructField("price", DoubleType(), True),
    StructField("unit", StringType(), True),
    StructField("quote_date", StringType(), True),
    StructField("source", StringType(), True),
])


HIVE_SYNC = os.environ.get("HIVE_SYNC", "0") == "1"   # 默认只写 MySQL（网页读它）


def save(df, name):
    """结果先写 MySQL 服务层；HIVE_SYNC=1 时再同步一份到 Hive。

    加速要点：
      - JDBC 批量写 + rewriteBatchedStatements，比默认逐条快数倍
      - truncate 只清空数据、不重建表
      - 不再 df.count()（写完后 count 会重跑整个聚合，白花几秒）
    """
    import time as _t
    t0 = _t.time()
    (df.write.mode("overwrite").format("jdbc")
       .option("url", URL).option("dbtable", name)
       .option("user", PROPS["user"]).option("password", PROPS["password"])
       .option("driver", PROPS["driver"])
       .option("batchsize", "20000")
       .option("truncate", "true")
       .save())
    print("[ok] %s -> MySQL, %.1fs" % (name, _t.time() - t0))
    if HIVE_SYNC:
        try:
            df.write.mode("overwrite").saveAsTable(name)
            print("[ok] %s -> Hive" % name)
        except Exception as exc:
            print("[warn] %s 写 Hive 失败（不影响网页）: %s" % (name, exc))


def main():
    spark = (SparkSession.builder.appName("market-analysis")
             .config("spark.sql.warehouse.dir", "hdfs://node1:8020/user/hive/warehouse")
             .config("hive.metastore.uris", "thrift://node1:9083")
             .config("spark.sql.shuffle.partitions", "2")
             .enableHiveSupport().getOrCreate())
    spark.sparkContext.setLogLevel("WARN")

    df = (spark.read.format("csv").option("header", True)
          .schema(schema).load(CSV))
    df = (df.na.drop(subset=["product", "price", "quote_date"])
            .filter((F.col("price") > 0) & (F.col("price") < 100)))
    df = df.cache()          # 6 次聚合共用一份缓存，避免反复读 CSV
    total = df.count()
    print("输入记录数:", total)
    if total == 0:
        print("没有数据，退出")
        return

    # ---------- 1. 每日每品种 ----------
    daily = (df.groupBy("quote_date", "product", "category")
               .agg(F.round(F.avg("price"), 2).alias("avg_price"),
                    F.round(F.min("price"), 2).alias("min_price"),
                    F.round(F.max("price"), 2).alias("max_price"),
                    F.count("*").alias("cnt"),
                    F.countDistinct("place").alias("places")))
    save(daily, "market_daily")

    # ---------- 2. 每月每品种 ----------
    month = (daily.withColumn("ym", F.substring("quote_date", 1, 7))
                  .groupBy("ym", "product", "category")
                  .agg(F.round(F.avg("avg_price"), 2).alias("avg_price"),
                       F.min("min_price").alias("min_price"),
                       F.max("max_price").alias("max_price"),
                       F.countDistinct("quote_date").alias("days"),
                       F.sum("cnt").alias("cnt")))
    save(month, "market_month")

    # ---------- 3. 价格区间分布 ----------
    band = (month.withColumn(
                "band",
                F.when(F.col("avg_price") < 5, "0-5 元")
                 .when(F.col("avg_price") < 10, "5-10 元")
                 .when(F.col("avg_price") < 20, "10-20 元")
                 .when(F.col("avg_price") < 50, "20-50 元")
                 .otherwise("50 元以上"))
            .groupBy("band").agg(F.count("*").alias("cnt"))
            .orderBy("band"))
    save(band, "market_band")

    # ---------- 4. 品种排行（覆盖天数） ----------
    top = (month.groupBy("product", "category")
                .agg(F.round(F.avg("avg_price"), 2).alias("avg_price"),
                     F.sum("days").alias("days"),
                     F.sum("cnt").alias("cnt"))
                .orderBy(F.desc("days")).limit(50))
    save(top, "market_top")

    # ---------- 5. 市场/产地维度 ----------
    place = (df.groupBy("place")
               .agg(F.countDistinct("product").alias("products"),
                    F.round(F.avg("price"), 2).alias("avg_price"),
                    F.countDistinct("quote_date").alias("days"),
                    F.count("*").alias("cnt"))
               .orderBy(F.desc("cnt")))
    save(place, "market_place")

    # ---------- 6. 品类维度 ----------
    cat = (month.groupBy("category")
                .agg(F.countDistinct("product").alias("products"),
                     F.round(F.avg("avg_price"), 2).alias("avg_price"),
                     F.sum("cnt").alias("cnt"))
                .orderBy(F.desc("cnt")))
    save(cat, "market_category")

    print("全部完成，输入记录数 =", total)
    sys.stdout.flush()
    os._exit(0)   # Spark JVM 退出阶段偶发挂起，写完数据直接退


if __name__ == "__main__":
    main()
