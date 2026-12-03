import time
import csv
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.service import Service
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# 蔬菜类别配置
VEGETABLE_CATEGORIES = [
    {"name": "叶菜类", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[1]/i'},
    {"name": "根和根茎类", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[2]/i'},
    {"name": "芽、花类", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[3]/i'},
    {"name": "瓜果类", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[4]/i'},
    {"name": "食用菌类", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[5]/i'},
    {"name": "其他蔬菜", "expand_xpath": '/html/body/div[2]/div[1]/div[2]/div[1]/ul/li[6]/i'},
]

def clear_selected_products(web):
    """取消所有已选择的品种"""
    try:
        # 查找所有已选择的品种（带有选中状态的复选框）
        selected_checkboxes = web.find_elements(By.XPATH, '//span[@class="el-checkbox__input is-checked"]')
        for checkbox in selected_checkboxes:
            try:
                # 点击取消选择
                web.execute_script("arguments[0].click();", checkbox)
                time.sleep(0.5)
            except Exception as e:
                print(f"取消选择品种时出错: {e}")
                continue
        print("已取消所有已选择的品种")
    except Exception as e:
        print(f"清除已选品种时出错: {e}")

def select_single_vegetable(web, category_expand_xpath, vegetable_idx):
    """选择单个蔬菜品种"""
    print(f"选择第 {vegetable_idx} 个蔬菜品种")

    # 先取消所有已选择的品种
    clear_selected_products(web)

    # 点击产品名称下拉栏
    chanpin = web.find_element(By.XPATH,
                               '//*[@id="app"]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
    web.execute_script("arguments[0].click();", chanpin)
    time.sleep(2)

    # 点击蔬菜左拉栏
    shucai = web.find_element(By.XPATH, '/html/body/div[2]/div[1]/div[1]/div[1]/ul/li[4]/i')
    web.execute_script("arguments[0].click();", shucai)
    time.sleep(2)

    # 点击指定的蔬菜类别展开栏
    category_element = web.find_element(By.XPATH, category_expand_xpath)
    web.execute_script("arguments[0].click();", category_element)
    time.sleep(2)

    try:
        # 点击指定的蔬菜左侧框
        vegetable_xpath = f'/html/body/div[2]/div[1]/div[3]/div[1]/ul/li[{vegetable_idx}]/label/span/span'
        vegetable_element = web.find_element(By.XPATH, vegetable_xpath)
        vegetable_name = vegetable_element.text.strip()
        web.execute_script("arguments[0].click();", vegetable_element)
        print(f"已选择蔬菜: {vegetable_name}")
        time.sleep(1)

        # 关闭产品名称下拉栏
        guanbi = web.find_element(By.XPATH,
                                  '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
        web.execute_script("arguments[0].click();", guanbi)
        time.sleep(2)

        return vegetable_name

    except Exception as e:
        print(f"选择第{vegetable_idx}个蔬菜时出错: {e}")
        # 即使出错也要关闭下拉栏
        try:
            guanbi = web.find_element(By.XPATH,
                                      '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
            web.execute_script("arguments[0].click();", guanbi)
            time.sleep(2)
        except:
            pass
        return None

def get_vegetable_count_in_category(web, category_expand_xpath):
    """获取某个类别的蔬菜品种数量"""
    try:
        # 点击产品名称下拉栏
        chanpin = web.find_element(By.XPATH,
                                   '//*[@id="app"]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
        web.execute_script("arguments[0].click();", chanpin)
        time.sleep(2)

        # 点击蔬菜左拉栏
        shucai = web.find_element(By.XPATH, '/html/body/div[2]/div[1]/div[1]/div[1]/ul/li[4]/i')
        web.execute_script("arguments[0].click();", shucai)
        time.sleep(2)

        # 点击指定的蔬菜类别展开栏
        category_element = web.find_element(By.XPATH, category_expand_xpath)
        web.execute_script("arguments[0].click();", category_element)
        time.sleep(2)

        # 获取蔬菜品种数量
        wait = WebDriverWait(web, 10)
        vegetable_elements = wait.until(
            EC.presence_of_all_elements_located(
                (By.XPATH, '/html/body/div[2]/div[1]/div[3]/div[1]/ul/li'))
        )
        vegetable_count = len(vegetable_elements)

        # 关闭下拉栏
        guanbi = web.find_element(By.XPATH,
                                  '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
        web.execute_script("arguments[0].click();", guanbi)
        time.sleep(2)

        return vegetable_count

    except Exception as e:
        print(f"获取蔬菜数量时出错: {e}")
        # 即使出错也要关闭下拉栏
        try:
            guanbi = web.find_element(By.XPATH,
                                      '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[1]/div/div[1]')
            web.execute_script("arguments[0].click();", guanbi)
            time.sleep(2)
        except:
            pass
        return 0

def set_location_and_time(web):
    """设置省份和时间范围"""
    # 省份
    shengfen = web.find_element(By.XPATH,
                                '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[2]/div/div/span/span')
    web.execute_script("arguments[0].click();", shengfen)
    time.sleep(2)

    # 选择四川省
    sichuan = web.find_element(By.XPATH, '/html/body/div[4]/div[1]/div[1]/ul/li[23]/span')
    web.execute_script("arguments[0].click();", sichuan)
    time.sleep(2)

    # 设置时间范围
    left_input = web.find_element(By.XPATH,
                                  '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[5]/div[1]/input')
    left_input.clear()
    left_input.send_keys("2025-01")
    time.sleep(2)

    right_input = web.find_element(By.XPATH,
                                   '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[5]/div[2]/input')
    right_input.clear()
    right_input.send_keys("2025-12")
    time.sleep(2)

def click_search(web):
    """点击查询按钮"""
    find = web.find_element(By.XPATH,
                            '/html/body/div[1]/div/section/main/div/div/section/main/div/div[1]/ul/li[5]/button[1]/span')
    web.execute_script("arguments[0].click();", find)
    time.sleep(8)  # 等待数据加载

def get_table_data(web):
    """获取表格数据"""
    data = []
    try:
        # 等待表格加载
        wait = WebDriverWait(web, 10)

        # 获取两个表格的行数
        date_rows = wait.until(
            EC.presence_of_all_elements_located(
                (By.XPATH,
                 '/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[4]/div[2]/table/tbody/tr'))
        )

        data_rows = wait.until(
            EC.presence_of_all_elements_located(
                (By.XPATH, '/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[3]/table/tbody/tr'))
        )

        print(f"找到 {len(date_rows)} 行日期数据")
        print(f"找到 {len(data_rows)} 行其他数据")

        min_rows = min(len(date_rows), len(data_rows))
        print(f"将处理 {min_rows} 行完整数据")

        # 循环获取每一行的数据
        for i in range(1, min_rows + 1):
            try:
                # 从表格获取品类、价格、单位
                title_xpath = f'/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[3]/table/tbody/tr[{i}]/td[2]/div'
                price_xpath = f'/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[3]/table/tbody/tr[{i}]/td[3]/div'
                unit_xpath = f'/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[3]/table/tbody/tr[{i}]/td[4]/div'

                title = web.find_element(By.XPATH, title_xpath).text.strip()
                price = web.find_element(By.XPATH, price_xpath).text.strip()
                unit = web.find_element(By.XPATH, unit_xpath).text.strip()

                # 从日期表格获取日期，增加错误处理
                date = ""
                try:
                    date_xpath = f'/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[4]/div[2]/table/tbody/tr[{i}]/td[1]/div'
                    date_element = web.find_element(By.XPATH, date_xpath)
                    date = date_element.text.strip()
                except Exception as date_e:
                    print(f"第{i}行日期获取失败: {date_e}，尝试备选xpath")
                    try:
                        # 备选的日期xpath
                        alt_date_xpath = f'/html/body/div[1]/div/section/main/div/div/section/main/div/div[3]/div/div[4]/table/tbody/tr[{i}]/td[1]/div'
                        date_element = web.find_element(By.XPATH, alt_date_xpath)
                        date = date_element.text.strip()
                    except Exception as alt_date_e:
                        print(f"备选日期xpath也失败: {alt_date_e}")
                        date = "未知日期"

                print(f"第{i}行: 品类={title}, 价格={price}, 单位={unit}, 日期={date}")
                data.append([title, price, unit, date])

            except ExceptFion as e:
                print(f"获取第{i}行数据时出错: {e}")
                continue

    except Exception as e:
        print(f"获取表格数据出错: {e}")

    return data

# 浏览器配置
edge_driver_path = r"D:\bisai\农作物数据分析项目文件\基于spark的惠农网农作物数据分析预测系统\venv\Scripts\MicrosoftWebDriver.exe"
service = Service(executable_path=edge_driver_path)
options = webdriver.EdgeOptions()

# 启动浏览器
web = webdriver.Edge(service=service, options=options)
web.maximize_window()  # 最大化窗口
web.get('https://ncpscxx.moa.gov.cn/#/queryDataMain/wholesalePrice?item=3&id=1')

time.sleep(14)  # 等待页面加载

# 定义要爬取的月份
months = list(range(1, 13))  # 1-12月

# 设置省份和时间范围（只需要设置一次）
set_location_and_time(web)

# 取消默认选择的品种（猪肉等）
print("取消默认选择的品种...")
clear_selected_products(web)

# 逐个处理所有蔬菜类别的品种（因为网站限制不能同时选择多个品种）
all_data = []

for category in VEGETABLE_CATEGORIES:
    category_name = category["name"]
    category_xpath = category["expand_xpath"]

    print(f"\n{'='*50}")
    print(f"开始处理蔬菜类别: {category_name}")
    print(f"{'='*50}")

    # 在开始处理新类别前，取消所有已选择的品种，确保干净的状态
    print(f"清理 {category_name} 类别的选择状态...")
    clear_selected_products(web)

    # 获取该类别的蔬菜品种数量
    print(f"正在获取 {category_name} 的蔬菜品种数量...")
    total_vegetables = get_vegetable_count_in_category(web, category_xpath)
    print(f"{category_name} 发现 {total_vegetables} 个蔬菜品种")

    if total_vegetables == 0:
        print(f"跳过类别 {category_name}，没有找到蔬菜品种")
        continue

    # 逐个处理该类别的蔬菜品种
    for vegetable_idx in range(1, total_vegetables + 1):
        print(f"\n--- 处理 {category_name} 的第 {vegetable_idx} 个蔬菜品种 ---")

        # 选择单个蔬菜品种
        vegetable_name = select_single_vegetable(web, category_xpath, vegetable_idx)
        if vegetable_name is None:
            print(f"跳过第 {vegetable_idx} 个蔬菜品种")
            continue

        # 点击查询
        click_search(web)

        # 获取数据
        batch_data = get_table_data(web)

        # 数据格式已经是[品类, 价格, 单位, 日期]，直接使用
        all_data.extend(batch_data)

        print(f"{category_name} 的第 {vegetable_idx} 个蔬菜品种完成，获取到 {len(batch_data)} 条数据")

        # 在处理完一个蔬菜品种后，清理选择状态，为下一个品种做准备
        clear_selected_products(web)

    print(f"类别 {category_name} 处理完成")

# 保存所有数据到CSV文件
csv_filename = "sichuan.csv"
if all_data:
    try:
        with open(csv_filename, 'w', newline='', encoding='utf-8-sig') as csvfile:
            writer = csv.writer(csvfile)
            # 写入表头
            writer.writerow(['月份', '品类', '价格', '单位', '日期'])
            # 写入数据
            writer.writerows(all_data)
        print(f"\n数据已成功保存到 {csv_filename}，共 {len(all_data)} 条记录")
    except Exception as e:
        print(f"保存CSV文件时出错: {e}")
else:
    print("没有获取到任何数据")

# 关闭浏览器
time.sleep(2)
web.quit()
print("浏览器已关闭")

