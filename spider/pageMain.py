import random
import re

import pandas as pd
import requests
from lxml import etree
import csv
import os
import time


class spider2(object):
    def __init__(self):
        self.headers = {
            'user-agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/104.0.0.0 Safari/537.36'
        }
        self.provinces = [
            '北京市', '天津市', '上海市', '重庆市',
            '河北省', '山西省', '内蒙古自治区',
            '辽宁省', '吉林省', '黑龙江省',
            '江苏省', '浙江省', '安徽省',
            '福建省', '江西省', '山东省',
            '河南省', '湖北省', '湖南省',
            '广东省', '海南省', '四川省',
            '贵州省', '云南省', '西藏自治区',
            '陕西省', '甘肃省', '青海省',
            '宁夏回族自治区', '新疆维吾尔自治区',
            '广西壮族自治区', '澳门特别行政区', '香港特别行政区'
        ]

    def init(self,path):
        directory = os.path.dirname(path)
        if not os.path.exists(directory+'/tempData.csv'):
            with open(directory+'/tempData.csv','a',newline='',encoding='utf-8') as wf :
                write = csv.writer(wf)
                write.writerow(["company","img","title","minPrice","maxPrice","startNum","province","address","hotNum"
                                   ,"askNum","dealNum","comNum","repurchNum","buyPrice","buyPeople",])


    def save_to_csv(self,resultData,path):
        directory = os.path.dirname(path)
        with open(directory+'/tempData.csv', 'a', newline='', encoding='utf-8') as f:
            write = csv.writer(f)
            write.writerow(resultData)

    def main(self,realUrl,path):
        spiderUrl = realUrl
        print(spiderUrl)
        pageText = requests.get(spiderUrl,headers=self.headers).text
        # print(pageText)
        e = etree.HTML(pageText)
        company = e.xpath('//div[@class="shop-com"]/a/div[@class="s-name"]/text()')[0]

        try:
            img = e.xpath('//div[@class="show-ctn"]/img/@src')[0]
        except:
            img = 'https://img.tukuppt.com/bg_grid/00/16/01/F33GOF4w1E.jpg!/fh/350'

        try:
            title = e.xpath('//div[@class="supply-price-show"]/h1/text()')[0]
        except:
            title = e.xpath('//div[@class="supply-price-show active-c"]/h1/text()')[0]

        priceList = e.xpath('//div[@class="d-p-value"]/div[@class="active-p"]/text()')[0]
        # '80.00-195.00元'
        # ['80.00','195.00']
        matches = re.findall(r'(\d+\.\d+)',priceList)

        if len(matches) == 2:
            minPrice = float(matches[0])
            maxPrice = float(matches[1])
        else:
            minPrice = float(matches[0])
            maxPrice = float(matches[0])

        try:
            startList = e.xpath('//div[@class="batch-num mar flex-c"][1]/div[1]/div[2]/div[@class="line-val"][1]/text()')[0]
            pattern = r'(\d+)'
            matches2 = re.findall(pattern, startList)
            startNum = int(matches2[0])
        except:
            startNum = 0

        addressList = e.xpath('//div[@class="batch-num mar flex-c"]/div[@class="line-val"][1]/text()')[0]
        address = addressList.strip()
        province_patrrn = r"|".join(self.provinces)
        matches3 = re.findall(fr"({province_patrrn})",addressList)
        province = matches3[0]

        hotNumList = e.xpath('//div[@class="line-val flex-center"]/img')
        hotNum = len(hotNumList)

        askNum = int(e.xpath('//div[@class="batch-num mar flex-c"]/div[@class="line-val"]/span[@class="s1"][1]/text()')[0].strip())
        dealNum = int(e.xpath('//div[@class="batch-num mar flex-c"]/div[@class="line-val"][2]/span[@class="s1"][1]/text()')[0].strip())
        comNum = int(e.xpath('//div[@class="batch-num mar flex-c"]/div[@class="line-val"][3]/span[@class="s1"][1]/text()')[0].strip())

        try:
            repurchNum = \
            e.xpath('//div[@class="com-bg"]/div[@class="com-ctn"]/div[@class="com-ctn-l"]/div[@class="t2"]/text()')[
                0].strip()
            pattern2 = r'(\d+\.\d+)'
            matches5 = re.findall(pattern2, repurchNum)
            repurchNum = float(matches5[0])
        except:
            repurchNum = 0

        try:
            buyPrice = \
                e.xpath(
                    '//div[@class="com-bg"]/div[@class="com-ctn"]/div[@class="com-ctn-l"]/div[@class="t3"]/span[@class="s1"]/text()')[
                    0].strip()
            pattern2 = r'(\d+)'
            matches6 = re.findall(pattern2, buyPrice)
            buyPrice = int(matches6[0])
        except:
            buyPrice = 0

        try:
            buyPeople = \
                e.xpath('//div[@class="com-ctn-r"]/div[@class="purchase-num"]/div[@class="t2"]/text()')[
                    0].strip()
            buyPeople = int(buyPeople)
        except:
            buyPeople = 0


        print(company,img,title,minPrice,maxPrice,startNum,province,address,hotNum,askNum,dealNum,comNum,repurchNum,buyPrice,buyPeople)
        self.save_to_csv([company,img,title,minPrice,maxPrice,startNum,province,address,hotNum,askNum,dealNum,comNum,repurchNum,buyPrice,buyPeople],path)


    def page_get_detail(self,path):
        self.init(path)
        print(path)
        df = pd.read_csv(path)
        cplumn_0 = df.iloc[:, 1].tolist()
        print(cplumn_0)
        for i in cplumn_0:
            self.main(i,path)

if __name__ == '__main__':
    # spiderObj = spider()
    # spiderObj.init()

    df = pd.read_csv('tempDetail.csv')
    cplumn_0 = df.iloc[:,1].tolist()
    # # print(cplumn_0)
    # for i in cplumn_0:
    #     try:
    #         spiderObj = spider()
    #         spiderObj.main(i)
    #
    #     except:
    #         continue
