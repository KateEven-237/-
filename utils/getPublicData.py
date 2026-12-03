from utils.query import querys

def getvegetabletable():
    vegetabletable = querys('select * from vegetabletable',[],'select')
    # print(vegetabletable[0])
    return vegetabletable


def getvegetableDealTop():
    vegetableDealTop = querys('select * from vegetableDealTop',[],'select')
    # print(vegetabletable[0])
    return vegetableDealTop

def getvegetableCAsk():
    vegetableCAsk = querys('select * from vegetableCAsk',[],'select')
    # print(vegetabletable[0])
    return vegetableCAsk


def getvegetableAddressTop():
    vegetableAddressTop = querys("select * from vegetableAddressTop",[],'select')

    return vegetableAddressTop

def getvegetableHotCount():
    vegetableHotCount = querys("select * from vegetableHotCount",[],'select')

    return vegetableHotCount

def getvegetablePDeal():
    vegetablePDeal = querys("select * from vegetablePDeal",[],'select')

    return vegetablePDeal



def getvegetablePRange():
    vegetablePRange = querys("select * from vegetablePRange",[],'select')

    return vegetablePRange


def getvegetablePeopleTop():
    vegetablePeopleTop = querys("select * from vegetablePeopleTop",[],'select')

    return vegetablePeopleTop


def getvegetableCCount():
    vegetableCCount = querys("select * from vegetableCCount",[],'select')

    return vegetableCCount


def getbuyPeopleCPeople():
    buyPeopleCPeople = querys("select * from buyPeopleCPeople",[],'select')

    return buyPeopleCPeople

def getvegetableCPeople():
    vegetableCPeople = querys("select * from vegetableCPeople",[],'select')

    return vegetableCPeople

def getvegetableProvinceC():
    vegetableProvinceC = querys("select * from vegetableProvinceC",[],'select')

    return vegetableProvinceC

def getvegetablePAvgSum():
    vegetablePAvgSum = querys("select * from vegetablePAvgSum",[],'select')

    return vegetablePAvgSum

def getvegetablePAvgPeole():
    vegetablePAvgPeole = querys("select * from vegetablePAvgPeole",[],'select')

    return vegetablePAvgPeole

def getvegetableRatio():
    vegetableRatio = querys("select * from vegetableRatio",[],'select')

    return vegetableRatio

def getvegetableRepurchNum():
    # Spark 写出的表名是全小写 vegetablerepurchNum；Linux 下 MySQL 表名区分大小写
    vegetableRepurchNum = querys("select * from vegetablerepurchNum",[],'select')

    return vegetableRepurchNum

