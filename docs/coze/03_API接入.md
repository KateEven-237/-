# 知耘2.0 平台数据接口 · 扣子接入指南

> 扣子要调用你平台的数据，需要满足两件事：
> ① 接口能被公网访问（HTTPS）；② 用 OpenAPI 描述告诉扣子怎么调。

---

## 一、接口清单

所有接口均为 `GET`，返回 `application/json`，字段 `ok` 为 `true/false`。

| # | 路径 | 用途 | 参数 |
|---|---|---|---|
| 1 | `/myApp/api/agent/overview/` | 平台数据总览 | 无 |
| 2 | `/myApp/api/agent/quote/` | 品种最新行情 + 60 日涨跌 + 30 日区间 | `product` |
| 3 | `/myApp/api/agent/volume/` | 成交量（吨），真实 + 推算 | `product`、`year`(可选) |
| 4 | `/myApp/api/agent/forecast/` | 销量预测 | `product`、`days`(1~30) |
| 5 | `/myApp/api/agent/product/` | 品种档案（品类/别名/价格区间/市场） | `name` |
| 6 | `/myApp/api/agent/search/` | 品种模糊搜索 | `keyword` |

### 调用示例

```bash
curl "http://127.0.0.1:8000/myApp/api/agent/quote/?product=西红柿"
```

### 返回示例（quote）

```json
{
  "ok": true,
  "product": "番茄",
  "matched_from": "西红柿",
  "last": {
    "date": "2026-11-27",
    "price": 2.0,
    "unit": "元/斤",
    "market": "重庆双福国际农贸城",
    "source": "cqnync",
    "url": "http://www.cqnync.cn/zt/snhbs/details.aspx?topicId=796534"
  },
  "change_60d_pct": 5.26,
  "stats_30d": { "avg": 2.14, "min": 1.8, "max": 2.6 },
  "history": [ { "date": "2026-10-29", "price": 1.9 } ]
}
```

### 返回示例（forecast）

```json
{
  "ok": true,
  "product": "土豆",
  "model": "LSTM 日级 7 天窗口",
  "val_mae_ton": 59.0,
  "trained_on": "2017-06~2022-07 重庆双福真实批发量（吨）",
  "forecast": [
    { "date": "2022-07-22", "volume_ton": 715.7 }
  ]
}
```

### 错误约定

```json
{ "ok": false, "error": "未找到品种：xx", "candidates": ["番茄", "土豆"] }
```

---

## 二、让接口能被公网访问

扣子在云端，访问不了你本机的 `127.0.0.1`。三种方案：

### 方案 A：内网穿透（最快，适合演示/答辩）

用 cpolar（国内访问稳定）：

```powershell
# 1. 官网注册后下载 cpolar，解压
# 2. 配置 token
cpolar authtoken <你的token>
# 3. 把本机 8000 暴露出去
cpolar http 8000
```

返回一个 `https://xxxx.cpolar.cn` 地址，那么：

```
https://xxxx.cpolar.cn/myApp/api/agent/overview/
```

就是公网地址。

> 免费版地址每次重启会变，答辩前固定跑一次即可。

### 方案 B：部署到云服务器

把 Django 放到一台有公网 IP 的服务器（阿里云/腾讯云），用 nginx + gunicorn：

```bash
gunicorn system.wsgi:application -b 0.0.0.0:8000 -w 4
```

nginx 反代到 8000，配 HTTPS 证书。

### 方案 C：直接用虚拟机对外

虚拟机 `192.168.88.101` 只在宿主机网段，不能直接被扣子访问；
需要把它桥接到公网（不推荐，涉及端口映射与安全）。

### 建议

- **答辩/演示**：方案 A（cpolar），5 分钟搞定。
- **长期运行**：方案 B。

---

## 三、鉴权（可选但建议）

在启动服务的环境变量里加：

```powershell
$env:AGENT_API_TOKEN = "你的随机串"
```

之后所有请求需带：

```
?token=你的随机串
```
或请求头：
```
X-Agent-Token: 你的随机串
```

扣子里在 HTTP 节点的「请求头」加 `X-Agent-Token`。

---

## 四、在扣子里创建插件（OpenAPI 方式）

1. 扣子 → 工作空间 → **插件** → **创建插件**
2. 插件名称：`知耘行情数据`；描述：`查询重庆农产品真实行情、成交量与销量预测`
3. 选择 **「导入 OpenAPI」**，粘贴下面的 YAML（把 `SERVER_URL` 换成你的公网地址）

```yaml
openapi: 3.0.0
info:
  title: 知耘农业行情数据
  description: 重庆双福国际农贸城真实行情、成交量与销量预测
  version: 1.0.0
servers:
  - url: SERVER_URL
paths:
  /myApp/api/agent/quote/:
    get:
      operationId: getQuote
      summary: 查询品种最新行情
      description: 返回指定品种的最新价格、单位、市场、60日涨跌百分比与近30天区间
      parameters:
        - name: product
          in: query
          required: true
          description: 品种名称，支持口语别名（西红柿、包菜、土豆）
          schema: { type: string }
      responses:
        '200':
          description: 行情数据
          content:
            application/json:
              schema: { type: object }
  /myApp/api/agent/volume/:
    get:
      operationId: getVolume
      summary: 查询品种成交量
      description: 返回品种按年的真实成交量（吨）与按月的推算成交量
      parameters:
        - name: product
          in: query
          required: true
          schema: { type: string }
        - name: year
          in: query
          required: false
          schema: { type: string }
      responses:
        '200':
          description: 成交量数据
          content:
            application/json:
              schema: { type: object }
  /myApp/api/agent/forecast/:
    get:
      operationId: getForecast
      summary: 销量预测
      description: 基于 LSTM 模型预测未来若干天的成交量（吨）
      parameters:
        - name: product
          in: query
          required: true
          schema: { type: string }
        - name: days
          in: query
          required: false
          schema: { type: string, default: '7' }
      responses:
        '200':
          description: 预测结果
          content:
            application/json:
              schema: { type: object }
  /myApp/api/agent/product/:
    get:
      operationId: getProductInfo
      summary: 品种档案
      description: 返回品种的品类、价格区间、覆盖市场数等
      parameters:
        - name: name
          in: query
          required: true
          schema: { type: string }
      responses:
        '200':
          description: 品种信息
          content:
            application/json:
              schema: { type: object }
  /myApp/api/agent/search/:
    get:
      operationId: searchProduct
      summary: 品种搜索
      description: 按关键词模糊搜索品种
      parameters:
        - name: keyword
          in: query
          required: true
          schema: { type: string }
      responses:
        '200':
          description: 搜索结果
          content:
            application/json:
              schema: { type: object }
  /myApp/api/agent/overview/:
    get:
      operationId: getOverview
      summary: 平台数据总览
      description: 返回行情与成交量的记录数、品种数、时间范围
      responses:
        '200':
          description: 总览
          content:
            application/json:
              schema: { type: object }
```

4. 保存后，在插件里逐个**测试**（填 `product=番茄` 看是否返回真实价格）
5. 发布插件

### 在工作流里使用

- 行情分支加 **HTTP 请求节点**（更简单）：

| 项 | 值 |
|---|---|
| 方法 | GET |
| URL | `{{SERVER_URL}}/myApp/api/agent/quote/` |
| 参数 | `product = {{product}}` |
| 超时 | 10s |
| 异常处理 | 忽略并继续（把返回置空） |

- 或在 LLM 节点里把插件作为**工具**挂载，让模型自己决定调用。

> 建议：**行情分支用固定的 HTTP 节点**（可控、可回显），
> 其余分支用知识库；不要让模型自由选工具，否则容易乱调。

---

## 五、联调检查表

| 检查 | 命令 | 期望 |
|---|---|---|
| 本机接口通 | `curl "http://127.0.0.1:8000/myApp/api/agent/overview/"` | `"ok": true` |
| 别名归一 | `curl ".../quote/?product=西红柿"` | `"product":"番茄"` |
| 无数据兜底 | `curl ".../quote/?product=不存在"` | `"ok": false` + 候选列表 |
| 预测可用 | `curl ".../forecast/?product=土豆&days=3"` | 3 条预测 |
| 公网可达 | 浏览器打开 `https://xxxx.cpolar.cn/myApp/api/agent/overview/` | JSON |
| 鉴权生效 | 带错误 token 请求 | `"token 无效"` |

---

## 六、注意事项

1. **接口必须返回 JSON**，扣子的 HTTP 节点默认按 JSON 解析；如果你的 Django 开了 CSRF，记得这些视图已加 `@csrf_exempt`。
2. **超时设 10 秒**：`forecast` 首次调用要加载模型，可能 2~5 秒。
3. **预测接口的日期是历史区间**（模型训练到 2022-07），如果用户问"明天"，回答时要说明模型的时间范围，避免误导。
4. **不要让 LLM 直接读整个 JSON**：JSON 里 `history` 有 30 条，会让上下文暴涨。
   在 HTTP 节点后用「代码节点」裁剪成摘要，例如只保留 `last`、`change_60d_pct`、`stats_30d`。
