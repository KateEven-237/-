# -*- coding: utf-8 -*-
"""销量（吨）的 Spark 聚合作业。

输入：HDFS /user/hadoop/tempData_volume.csv
      product, quote_date, ym, volume_ton, kind   (kind = real / est)
输出（写 MySQL bigdata）：
      market_volume_month   每月每品种：合计吨位、日均、天数
      market_volume_year    每年每品种：合计吨位、天数
      market_volume_total   每年全市场合计（前十品种）
运行：spark-submit --master local[2] --driver-memory 1500m sparkVolume.py
"""
import os
import sys

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (DoubleType, StringType, StructField, StructType)

CSV = "hdfs://node1:8020/user/hadoop/tempData_volume.csv"
URL = ("jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true"
       "&characterEncoding=UTF-8&connectionCollation=utf8mb4_general_ci")
PROPS = {"user": "root", "password": "root", "driver": "com.mysql.cj.jdbc.Driver"}

schema = StructType([
    StructField("product", StringType(), True),
    StructField("quote_date", StringType(), True),
    StructField("ym", StringType(), True),
    StructField("volume_ton", DoubleType(), True),
    StructField("kind", StringType(), True),
])


def save(df, name):
    (df.write.mode("overwrite").format("jdbc")
       .option("url", URL).option("dbtable", name)
       .option("user", PROPS["user"]).option("password", PROPS["password"])
       .option("driver", PROPS["driver"]).save())
    print("[ok] %s -> MySQL, rows=%d" % (name, df.count()))


def main():
    spark = (SparkSession.builder.appName("market-volume")
             .config("spark.sql.shuffle.partitions", "2")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")

    df = spark.read.format("csv").option("header", True).schema(schema).load(CSV)
    df = df.na.drop(subset=["product", "quote_date", "volume_ton"])
    total = df.count()
    print("输入记录数:", total)
    if total == 0:
        return

    # 每月每品种
    month = (df.groupBy("ym", "product")
               .agg(F.round(F.sum("volume_ton"), 1).alias("total_ton"),
                    F.round(F.avg("volume_ton"), 1).alias("avg_ton"),
                    F.countDistinct("quote_date").alias("days"),
                    F.min("kind").alias("kind"))
               .orderBy("ym", F.desc("total_ton")))
    save(month, "market_volume_month")

    # 每年每品种
    year = (month.withColumn("year", F.substring("ym", 1, 4))
                 .groupBy("year", "product")
                 .agg(F.round(F.sum("total_ton"), 1).alias("total_ton"),
                      F.sum("days").alias("days"))
                 .orderBy("year", F.desc("total_ton")))
    save(year, "market_volume_year")

    # 每年全市场合计
    tot = (df.withColumn("year", F.substring("quote_date", 1, 4))
             .groupBy("year")
             .agg(F.round(F.sum("volume_ton"), 0).alias("total_ton"),
                  F.countDistinct("product").alias("products"),
                  F.countDistinct("quote_date").alias("days"))
             .orderBy("year"))
    save(tot, "market_volume_total")

    print("销量聚合完成，输入记录数 =", total)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
