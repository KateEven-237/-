#coding:utf8


#导包
import os
from pyspark.sql import SparkSession
from pyspark.sql.functions import monotonically_increasing_id
from pyspark.sql.types import StructField,StructType,StringType,IntegerType,FloatType

if __name__ == '__main__':

    # spark = SparkSession.builder.appName("sparkSQL").master("local[*]"). \
    #     config("spark.sql.shuffle.partitions", 2). \
    #     config("spark.sql.warehouse.dir", "hdfs://node1:8020/user/hive/warehouse"). \
    #     config("hive.metastore.uris", "thrift://node1:9083"). \
    #     enableHiveSupport(). \
    #     getOrCreate()

    spark = SparkSession.builder.appName("sparkSQL").master("local[*]"). \
        config("spark.sql.shuffle.partitions", 2). \
        config("spark.sql.warehouse.dir", "hdfs://node1:8020/user/hive/warehouse"). \
        config("hive.metastore.uris", "thrift://node1:9083"). \
        config("spark.jars", "/tmp/mysql-connector-java.jar"). \
        enableHiveSupport(). \
        getOrCreate()

    schema = StructType().add("company", StringType(), nullable=True). \
        add("img", StringType(),nullable=True). \
        add( "title", StringType(), nullable=True). \
        add("minPrice", FloatType(), nullable=True). \
        add("maxPrice", FloatType(), nullable=True). \
        add("startNum", IntegerType(), nullable=True). \
        add( "province", StringType(), nullable=True). \
        add("address", StringType(), nullable=True). \
        add("hotNum", IntegerType(), nullable=True). \
        add("askNum", IntegerType(), nullable=True). \
        add("dealNum", IntegerType(), nullable=True). \
        add("comNum", IntegerType(), nullable=True). \
        add("repurchNum", FloatType(), nullable=True). \
        add("buyPrice", IntegerType(),nullable=True). \
        add("buyPeople",IntegerType(),nullable=True)


    df = spark.read.format("csv").\
        option("sep",",").\
        option("header",True).\
        option("encoding","utf-8").\
        schema(schema=schema).\
        load('./tempData.csv')

    #清洗
    df.drop_duplicates()
    df.na.drop()

    df = df.withColumn("id",monotonically_increasing_id())

    #sql
    # df.write.mode("overwrite").\
    #     format("jdbc"). \
    #     option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
    #     option("dbtable","vegetabletable"). \
    #     option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
    #     option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
    #     option("encoding", "utf-8"). \
    #     save()
    #
    df.write.mode("overwrite").\
        format("jdbc"). \
        option("url", "jdbc:mysql://node1:3306/bigdata?useSSL=false&useUnicode=true&charset=utf8"). \
        option("dbtable","vegetabletable"). \
        option("user", os.environ.get("SPARK_MYSQL_USER", "root")). \
        option("password", os.environ.get("SPARK_MYSQL_PASSWORD", "")). \
        option("encoding", "utf-8"). \
        option("driver", "com.mysql.cj.jdbc.Driver"). \
        save()

    df.write.mode("overwrite").saveAsTable("vegetabletable","parquet")
    spark.sql("select * from vegetabletable").show()
