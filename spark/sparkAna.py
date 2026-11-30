# coding:utf8


# 导包
import os
from pyspark.sql import SparkSession
from pyspark.sql.functions import monotonically_increasing_id
from pyspark.sql.types import StructField, StructType, StringType, IntegerType, FloatType
from pyspark.sql.functions import count, avg, regexp_extract, max, month, year, desc
import pyspark.sql.functions as F

if __name__ == '__main__':
    spark = SparkSession.builder.appName("sparkSQL").master("local[*]"). \
        config("spark.sql.shuffle.partitions", 2). \
        config("spark.sql.warehouse.dir", "hdfs://node1:8020/user/hive/warehouse"). \
        config("hive.metastore.uris", "thrift://node1:9083"). \
        config("spark.jars", "/tmp/mysql-connector-java.jar"). \
        enableHiveSupport(). \
        getOrCreate()

    # 读取
    vegetabletable = spark.read.table('vegetabletable')

    # 1
    result1 = vegetabletable.orderBy(vegetabletable.dealNum.desc()).limit(10)

    result1.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableDealTop"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result1.write.mode("overwrite").saveAsTable("vegetableDealTop", "parquet")
    spark.sql("select * from vegetableDealTop").show()

    # 2
    result2 = vegetabletable.groupby("company").agg(F.sum("askNum").alias("totalAskNum"))

    result2.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableCAsk"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result2.write.mode("overwrite").saveAsTable("vegetableCAsk", "parquet")
    spark.sql("select * from vegetableCAsk").show()

    # 3
    result213 = vegetabletable.groupby("address").agg(F.count('*').alias("count"))
    result3 = result213.orderBy(F.col("count").desc()).limit(10)

    result3.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableAddressTop"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result3.write.mode("overwrite").saveAsTable("vegetableAddressTop", "parquet")
    spark.sql("select * from vegetableAddressTop").show()

    # 4
    result4 = vegetabletable.groupby("hotNum").agg(F.count('*').alias("count"))

    result4.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableHotCount"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result4.write.mode("overwrite").saveAsTable("vegetableHotCount", "parquet")
    spark.sql("select * from vegetableHotCount").show()

    # 5
    resultP = vegetabletable.groupby("province").agg(F.sum("dealNum").alias("totalDealNum"))

    #
    result5 = resultP.orderBy(F.col("totalDealNum").desc())

    result5.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablePDeal"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result5.write.mode("overwrite").saveAsTable("vegetablePDeal", "parquet")
    spark.sql("select * from vegetablePDeal").show()

    # cp

    # 7
    resultPrice = vegetabletable.withColumn("price_range",
                                            F.when(F.col("minPrice").between(0, 5), "0-5")
                                            .when(F.col("minPrice").between(6, 10), "5-10")
                                            .when(F.col("minPrice").between(11, 20), "10-20")
                                            .when(F.col("minPrice").between(21, 50), "20-50")
                                            .when(F.col("minPrice").between(51, 100), "50-100")
                                            .when(F.col("minPrice") > 100, "100以上")
                                            .otherwise("其他")  # 处理超出范围的情况
                                            )

    result7 = resultPrice.groupby("price_range").agg(F.count('*').alias('count'))

    result7.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablePRange"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result7.write.mode("overwrite").saveAsTable("vegetablePRange", "parquet")
    spark.sql("select * from vegetablePRange").show()

    # 8
    result8 = resultPrice.orderBy("buyPeople", ascending=False).limit(10)

    result8.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablePeopleTop"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result8.write.mode("overwrite").saveAsTable("vegetablePeopleTop", "parquet")
    spark.sql("select * from vegetablePeopleTop").show()

    # 9
    company_count = vegetabletable.groupby("company").agg(F.count('*').alias('count'))

    result9 = company_count.orderBy("count", ascending=False)

    result9.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableCCount"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result9.write.mode("overwrite").saveAsTable("vegetableCCount", "parquet")
    spark.sql("select * from vegetableCCount").show()

    # 10
    company_count2 = vegetabletable.groupby("company").agg(F.sum("buyPeople").alias('buyPeople_sum'))

    result10 = company_count2.orderBy("buyPeople_sum", ascending=False)

    result10.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "buyPeopleCPeople"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result10.write.mode("overwrite").saveAsTable("buyPeopleCPeople", "parquet")
    spark.sql("select * from buyPeopleCPeople").show()

    # 11
    result11 = vegetabletable.groupby("province").agg(F.count('*').alias('count'))

    result11.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableProvinceC"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result11.write.mode("overwrite").saveAsTable("vegetableProvinceC", "parquet")
    spark.sql("select * from vegetableProvinceC").show()

    #12
    result12 = vegetabletable.groupby("province").agg(
        F.avg("dealNum").alias("avg_deal"),
        F.sum("dealNum").alias("sum_Deal")
    )

    result12.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablePAvgSum"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result12.write.mode("overwrite").saveAsTable("vegetablePAvgSum", "parquet")
    spark.sql("select * from vegetablePAvgSum").show()

    #13
    result13 = vegetabletable.groupby("province").agg(
        F.avg("buyPrice").alias("avg_Pri"),
        F.avg("buyPeople").alias("avg_Peo")
    )

    result13.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablePAvgPeole"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result13.write.mode("overwrite").saveAsTable("vegetablePAvgPeole", "parquet")
    spark.sql("select * from vegetablePAvgPeole").show()

    #14

    result14 = vegetabletable.groupby("province").agg(
        F.avg("askNum").alias("avg_Ask"),
        F.avg("dealNum").alias("avg_Deal"),
        (F.avg("askNum") / F.avg("dealNum")).alias("ask_deal_ratio")

    )

    result14.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetableRatio"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result14.write.mode("overwrite").saveAsTable("vegetableRatio", "parquet")
    spark.sql("select * from vegetableRatio").show()


    #15
    result15 = vegetabletable.orderBy("repurchNum",ascending=False).limit(10)

    result15.write.mode("overwrite"). \
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable", "vegetablerepurchNum"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    result15.write.mode("overwrite").saveAsTable("vegetablerepurchNum", "parquet")
    spark.sql("select * from vegetablerepurchNum").show()
