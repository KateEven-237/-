import random
import requests
from lxml import etree
import csv
import os
import time


class spider(object):
    def __init__(self):
        self.headers = {
            'user-agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/104.0.0.0 Safari/537.36'
        }


    def init(self,path):
        if not os.path.exists(path+'/tempDetail.csv'):
            with open(path+'/tempDetail.csv','a',newline='',encoding='utf-8') as wf :
                write = csv.writer(wf)
                write.writerow(['title','detailLink'])

    def save_to_csv(self,resultData,path):
        with open(path+'/tempDetail.csv', 'a', newline='', encoding='utf-8') as f:
            write = csv.writer(f)
            write.writerow(resultData)

    def main(self,index,path):
        # aurl = 'https://www.cnhnb.com/p/lylzz-0-0-0-0-{index}/'
        spiderUrl = f'https://www.cnhnb.com/p/sglzz-0-0-0-0-{index}/'
        # print(spiderUrl)
        pageText = requests.get(spiderUrl,headers=self.headers).text
        # print(pageText)
        e = etree.HTML(pageText)
        firstList = e.xpath('//div[@class="l-bg"]/div[@class="supply-list"]/div[@class="supply-item"]')
        # print(firstList)
        # print(len(firstList))
        for alist in firstList:
            # https: // www.cnhnb.com / gongying / 4900342 /
            FirstDetail = 'https://www.cnhnb.com'
            detailLink = alist.xpath('.//a[@class="com-bg"]/@href')[0]
            realDetail = FirstDetail + detailLink
            title = alist.xpath('.//div[@class="title-field"]/div[@class="title"]/h2/text()')[0]
            print(title,realDetail)
            self.save_to_csv([title,realDetail],path)
            # break

    def page_get_data(self,pageStart,pageEnd,path):
        self.init(path)
        for i in range(pageStart, pageEnd):
            self.main(i,path)
            time.sleep(random.randint(1,2))
if __name__ == '__main__':
    spideeObj = spider()
    # spideeObj.init()

    # for i in range(1,101):
    #     print(i)
    #     spideeObj = spider()
    #     spideeObj.main(i)
    #     time.sleep(random.randint(1,2))