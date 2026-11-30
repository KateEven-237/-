import time
import csv
import re  # 用于提取采购量中的数字
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from collections import defaultdict

# --- 浏览器配置 ---
edge_driver_path = r"D:\bisai\农作物数据分析项目文件\基于spark的惠农网农作物数据分析预测系统\venv\Scripts\MicrosoftWebDriver.exe"
service = Service(executable_path=edge_driver_path)
options = webdriver.EdgeOptions()

# 方法：使用EdgeOptions配置浏览器选项
web = webdriver.Edge(service=service, options=options)

# --- 数据存储结构 ---
# 方法：使用defaultdict创建默认值为[0, 0]的字典，存储[出现次数, 总采购量]
vegetable_data = defaultdict(lambda: [0, 0])

# CSV文件名
csv_file = "./nongye.csv"

try:
    # --- 1. 访问目标页面 ---
    # 方法：使用driver.get()加载网页
    web.get("https://www.cnhnb.com/purchase/sczw/")

    # 方法：使用显式等待确保页面加载
    wait = WebDriverWait(web, 15)
    time.sleep(3)  # 额外等待确保完全加载

    # --- 2. 点击"最近30天发布"复选框 ---
    # 方法：使用XPath定位元素，is_selected()检查状态
    try:
        checkbox = web.find_element(
            By.XPATH,
            '//*[@id="__layout"]/div/div/div[2]/div/div[3]/div[1]/div[1]/div[3]/input'
        )
        if not checkbox.is_selected():
            checkbox.click()
            print("已筛选'最近30天发布'的数据")
        time.sleep(3)  # 等待筛选结果
    except:
        print("未能找到筛选复选框，继续爬取所有数据")

    # --- 3. 获取总页数 ---
    # 方法：使用XPath定位所有页码元素，提取数字
    page_elements = web.find_elements(
        By.XPATH,
        '//div[contains(@class, "page")]//a[contains(@class, "number")]'
    )

    # 方法：提取数字页码，找到最大值
    max_page = 1
    for elem in page_elements:
        try:
            page_num = elem.text.strip()
            if page_num.isdigit():
                max_page = max(max_page, int(page_num))
        except:
            pass
    print(f"总页数: {max_page}")

    # --- 4. 遍历所有页面，提取数据 ---
    for current_page in range(1, max_page + 1):
        print(f"爬取第 {current_page} 页...")

        # 翻页处理
        if current_page > 1:
            try:
                # 方法：使用XPath和text()定位特定页码按钮
                page_btn = web.find_element(
                    By.XPATH,
                    f'//div[contains(@class, "page")]//a[contains(@class, "number") and text()="{current_page}"]'
                )
                page_btn.click()
                time.sleep(3)  # 等待新页面加载
            except:
                print(f"无法翻到第 {current_page} 页，停止")
                break

        # --- 5. 提取当前页的蔬菜数据 ---
        # 方法：使用XPath定位表格中的每一行
        rows = web.find_elements(
            By.XPATH,
            '//*[@id="__layout"]/div/div/div[2]/div/div[3]/div[1]/div[2]/table/tbody/a'
        )

        print(f"本页找到 {len(rows)} 个采购条目")

        # 遍历每一行提取数据
        for row_index, row in enumerate(rows, 1):
            try:
                # 方法1：使用相对XPath定位蔬菜名称
                # 从当前行(row)开始查找蔬菜名称
                vegetable_name = row.find_element(
                    By.XPATH,
                    './tr/td[1]//span'  # 在第一个td中查找任意层级的span
                ).text.strip()

                # 方法2：使用相对XPath定位采购量
                purchase_amount = row.find_element(
                    By.XPATH,
                    './tr/td[2]//span'  # 在第二个td中查找任意层级的span
                ).text.strip()

                # 方法：使用正则表达式提取采购量中的数字
                # 匹配类似"100斤/单次"中的数字部分
                match = re.search(r'(\d+\.?\d*)', purchase_amount)
                amount = float(match.group(1)) if match else 0

                # 更新数据：出现次数+1，采购量累加
                vegetable_data[vegetable_name][0] += 1
                vegetable_data[vegetable_name][1] += amount

                print(f"  提取: {vegetable_name} - 采购量: {amount}")

            except Exception as e:
                # 如果上述方法失败，尝试备用方案
                try:
                    # 备用方法：使用更直接的XPath
                    vegetable_name = row.find_element(
                        By.XPATH,
                        './/span[@class="product-text" or contains(@class, "product")]'
                    ).text.strip()

                    # 查找采购量
                    purchase_spans = row.find_elements(By.XPATH, './/span')
                    for span in purchase_spans:
                        text = span.text.strip()
                        if "斤" in text or "吨" in text or "kg" in text:
                            match = re.search(r'(\d+\.?\d*)', text)
                            if match:
                                amount = float(match.group(1))
                                vegetable_data[vegetable_name][0] += 1
                                vegetable_data[vegetable_name][1] += amount
                                print(f"  提取(备): {vegetable_name} - 采购量: {amount}")
                                break
                except:
                    print(f"  第{row_index}行提取失败")

        # 方法：礼貌等待，避免请求过快
        time.sleep(1)

    # --- 6. 将数据写入CSV文件 ---
    print(f"\n统计完成，共找到 {len(vegetable_data)} 种蔬菜")

    # 方法：按出现次数降序排序
    sorted_data = sorted(
        vegetable_data.items(),
        key=lambda x: x[1][0],  # 按出现次数排序
        reverse=True
    )

    with open(csv_file, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        # 写入表头
        writer.writerow(['蔬菜名称', '出现次数', '总采购量(斤)'])

        # 写入每一行数据
        for vegetable, (count, total_amount) in sorted_data:
            writer.writerow([vegetable, count, total_amount])

    print(f"数据已保存到: {csv_file}")

    # --- 7. 显示统计结果 ---
    print("\n出现次数最多的前10种蔬菜:")
    for i, (vegetable, (count, total_amount)) in enumerate(sorted_data[:10], 1):
        print(f"{i:2d}. {vegetable:15s} - {count:3d}次, 总采购量: {total_amount:7.1f}斤")

except Exception as e:
    print(f"程序运行出错: {e}")

finally:
    # 关闭浏览器
    web.quit()