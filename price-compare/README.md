# PriceRadar · 电商商品价格自动化采集与对比工具

从京东、淘宝、拼多多批量采集关键词商品（名称 / 价格 / 原价 / 销量 / 店铺评分 / 链接），
自动完成**清洗去重 → 价格排序 → 性价比评分 → 价格趋势 → 横向对比 → 图表可视化**，
同时提供**可直接运行的命令行工具**和**可输入关键词现场运行脚本的演示网页**。

> ⚠️ 默认使用**确定性离线模拟数据**（同一关键词结果完全可复现），保证工具在无网络、
> 无账号、无浏览器的环境中开箱即跑；`--mode live` 提供真实 HTTP 抓取适配器（最佳努力）。
> 电商平台普遍存在登录墙、风控签名与异步渲染，生产用途请走官方开放平台 / 授权数据服务，
> 并遵守目标平台服务条款。

---

## 一、快速开始

环境要求：Python **3.10+**（开发与验证使用 3.14）。核心、CLI、Web 服务**仅依赖标准库**。

```bash
cd price-compare

# 1) 命令行：运行内置示例（无线蓝牙耳机），终端表格输出
python -m price_compare search --example

# 2) 命令行：任意关键词搜索
python -m price_compare search "机械键盘" --platforms jd,taobao,pdd --limit 8

# 3) 导出 JSON / CSV / 单文件可视化 HTML 报告
python -m price_compare search "跑步鞋" \
  --format json -o result.json \
  --html report.html

# 4) 启动演示网页（浏览器打开 http://127.0.0.1:8000）
python -m price_compare web --host 127.0.0.1 --port 8000
```

也可以省略 `search` 子命令：`python -m price_compare "充电宝" --limit 6`。

演示网页初始化时会**自动运行内置示例**，页面直接给出：

* 一份 **原始采集数据示例**（30 条，含重复 ID、营销前缀近似重复等脏数据，可展开查看每条的清洗判定）；
* 一份对应的 **结果示例**（24 条有效商品、KPI、推荐卡片、3 张 SVG 图表、排序对比表、横向对比弹窗）。

仓库内还附带两份已生成的示例产物，可直接打开：

* [examples/sample_result.json](examples/sample_result.json) — 示例完整结构化结果（含原始数据、趋势序列、清洗报告）；
* [examples/sample_report.html](examples/sample_report.html) — 自包含单文件可视化报告（双击离线打开）。

---

## 二、整体架构设计

### 2.1 分层架构

```
┌─────────────────────────── 接入层（Interfaces） ───────────────────────────┐
│  cli.py 命令行（table / json / csv / HTML 报告）                            │
│  web/server.py 标准库 HTTP 服务 + web/static 演示单页（原生 JS + SVG）       │
└───────────────┬───────────────────────────────────┬───────────────────────┘
                │ 调用                               │ 子进程现场运行
                ▼                                    ▼
┌─────────────────────────── 用例编排层（core.py） ──────────────────────────┐
│  run_search(keyword, platforms, limit, mode)                               │
│  采集 → 清洗 → 分析 → 组装 JSON 安全结果；CLI 与 Web 共用同一入口            │
└──────┬───────────────────────────────┬───────────────────────┬────────────┘
       ▼                               ▼                       ▼
┌──────────────┐              ┌──────────────────┐    ┌──────────────────┐
│ 数据源适配层  │              │   数据处理层      │    │   可视化层       │
│ sources/      │  Product[]   │ processing/       │    │ visualize/       │
│ 统一接口       │ ───────────▶ │ cleaner 清洗去重  │ ──▶ │ report.py        │
│ JD/TB/PDD/Sim │              │ analyze 评分趋势  │    │ 内联前端→单HTML   │
└──────────────┘              └──────────────────┘    └──────────────────┘
```

**核心设计原则**

1. **适配器模式 + 统一数据模型**：每个平台一个数据源适配器，全部产出统一的
   [`Product`](price_compare/models.py) 数据类；新增平台只需实现一个适配器并在工厂注册，
   清洗、分析、CLI、网页、报告全部零改动（开闭原则）。
2. **管道式单向数据流**：`原始 Product[] → clean_products → analyze → dict/渲染`，
   处理层均为纯函数式逻辑，不发网络请求，可独立单测。
3. **一套核心，三种出口**：终端表格、JSON/CSV 文件、网页/HTML 报告消费同一份结果结构；
   网页搜索框提交后，后端通过 `subprocess` **现场执行同一条 CLI 命令**
   （`python -m price_compare search ... --format json`），页面命令行会实时显示正在运行的命令。
4. **零依赖可运行 + 可选增强**：Web 服务用 `http.server`，图表用手写内联 SVG，
   不依赖 Flask / pandas / ECharts CDN；`requests` 仅在 live 抓取时可选。

### 2.2 目录结构

```
price-compare/
├── price_compare/
│   ├── __main__.py            # python -m price_compare 入口
│   ├── cli.py                 # argparse 命令行（search / web，表格/CSV/JSON 渲染）
│   ├── core.py                # 用例编排：采集→清洗→分析（CLI 与 Web 共用）
│   ├── config.py              # 平台注册表、评分权重、趋势天数等配置
│   ├── models.py              # Product 统一商品模型
│   ├── sources/               # 数据获取层
│   │   ├── base.py            # BaseSource 抽象类 + LiveHTTPAdapter（会话/请求头/超时）
│   │   ├── simulated.py       # 确定性模拟源（品类知识库 + 脏数据注入）
│   │   ├── jd.py              # 京东适配器（模拟委托 + live HTML 解析）
│   │   ├── taobao.py          # 淘宝适配器（g_page_config JSON 解析）
│   │   ├── pdd.py             # 拼多多适配器（rawData/JSON 片段解析）
│   │   └── factory.py         # 平台工厂与参数校验
│   ├── processing/            # 数据处理层
│   │   ├── cleaner.py         # 字段规整/标题归一化/精确+近似去重/清洗报告
│   │   └── analyze.py         # 排序/30天趋势/性价比评分/徽章/平台统计/对比
│   ├── visualize/
│   │   └── report.py          # 复用网页资源，内联生成单文件 HTML 报告
│   └── web/
│       ├── server.py          # 标准库 ThreadingHTTPServer + /api/search 子进程跑 CLI
│       └── static/            # index.html / styles.css / app.js（无外部 CDN）
├── examples/                  # 内置示例的 JSON 结果与 HTML 报告
└── requirements.txt           # requests 为可选项
```

---

## 三、数据获取核心逻辑

### 3.1 统一采集接口

所有数据源实现同一个抽象方法：

```python
class BaseSource(abc.ABC):
    platform: str
    platform_name: str

    @abc.abstractmethod
    def search(self, keyword: str, limit: int = 8) -> list[Product]: ...
```

[`Product`](price_compare/models.py) 统一字段：`platform / platform_product_id / title /
price / original_price / sales / sales_text / shop_name / shop_rating / url /
location / collected_at / source_mode`，以及处理阶段回填的
`value_score / badges / price_trend / normalized_title`。

### 3.2 确定性模拟源（默认，保证可运行）

[`sources/simulated.py`](price_compare/sources/simulated.py) 按真实搜索结果的数据形态生成数据：

* **品类知识库**：内置耳机、手机、笔记本、键盘、鼠标、智能手表、跑鞋 7 类的真实品牌/型号/价位带
  （如「漫步者 LolliPods Pro ¥199–329」「索尼 WF-1000XM5 ¥1499–1999」），未命中品类时用通用品牌模板；
* **平台差异化画像**：价格系数（京东 1.00 / 淘宝 0.86 / 拼多多 0.68）、评分倾向、店铺后缀、
  商品 ID 前缀、销量分布（对数正态，拼多多走量更大）；
* **确定性**：随机种子由 `MD5(关键词|平台|序号|型号)` 派生，同一关键词任意次运行结果一致，
  便于演示、测试与生成固定示例；
* **刻意注入脏数据用于验证清洗效果**：
  1. 每个平台前 3 条为**跨平台同款**（同标题、不同平台价/销量/评分），供横向对比；
  2. 追加 1 条**同 ID 完全重复**记录；
  3. 追加 1 条带 `【爆款热卖】` 营销前缀、同标题同价但新 ID 的**近似重复铺货**记录。

因此默认示例稳定呈现 `30 条原始 → 24 条干净（精确去重 3 + 近似去重 3）`。

### 3.3 live 真实抓取适配器（最佳努力）

[`sources/base.py`](price_compare/sources/base.py) 的 `LiveHTTPAdapter` 封装了
`requests.Session`、浏览器 UA、中文编码自动识别、超时（默认 8s）与礼貌延时；三个平台子类各自实现
`parse_html`：

| 平台 | 搜索入口 | 解析策略 | 现实限制 |
|---|---|---|---|
| 京东 | `search.jd.com/Search?keyword=` | 正则提取 `gl-item` 块的 `data-sku / p-price / p-name / curr-shop / data-score` | 新页面价格与评论走 JS 异步接口，可能解析为空 |
| 淘宝 | `s.taobao.com/search?q=` | 定位并 `JSONDecoder.raw_decode` 解析内嵌 `g_page_config`，遍历 `auctions` | 多数请求跳转登录/验证页 |
| 拼多多 | `mobile.yangkeduo.com/search_result.html?search_key=` | 解析 `window.rawData/__INITIAL_STATE__` 或商品 JSON 片段（价格由分转元） | 商品接口需 anti-content 签名 |

抓不到结构化数据时**不会伪造数据**，而是抛出 `LiveFetchError` 并提示切回模拟源；
单平台失败会记录到结果的 `errors` 字段，其余平台继续处理。

### 3.4 接入真实生产数据的推荐路径

1. **官方开放平台/联盟 API**：京东联盟（京东宙斯）、淘宝客/淘宝开放平台、拼多多多多进宝（pdd.ddk），
   把对应适配器的 `search()` 替换为带 AppKey/签名的 API 调用即可，返回映射为 `Product`；
2. **已授权的数据服务或自有采集集群**：在 `sources/` 新增适配器并在 `factory._REGISTRY` 注册；
3. 遵守 robots、频率限制与数据合规要求，仅采集有权使用的数据。

---

## 四、数据清洗与分析核心逻辑

代码见 [`processing/cleaner.py`](price_compare/processing/cleaner.py) 与
[`processing/analyze.py`](price_compare/processing/analyze.py)。

### 4.1 清洗流水线（每一步都计入 `clean_report`）

1. **字段规整与合法性过滤**：标题/店铺去空白，价格保留两位小数；丢弃无标题、无商品 ID、价格 ≤ 0 的记录；
2. **标题归一化**：用正则移除 `【爆款】【限时秒杀】` 等含促销词的括号标签，再去除标点/空白/大小写差异，
   得到 `normalized_title`；
3. **精确去重**：键为 `(平台, platform_product_id)`，同 ID 只保留第一条；
4. **近似去重**：键为 `(平台, normalized_title, 0.1 元价格桶)`，同键冲突时**保留销量更高的主链接**。

> 关键策略：**跨平台同款不合并**。京东/淘宝/拼多多上的同名商品是不同报价主体，
> 正是横向对比的对象；去重只针对同一平台内的重复/铺货记录。

### 4.2 排序与性价比评分

* 清洗结果统一**按当前价从低到高排序**（同价时销量高者在前）；
* 性价比综合分（0–100，权重可在 `config.SCORE_WEIGHTS` 调整）：

```
价格分 = 全网最低价 / 当前价 × 100
评分分 = clip((店铺评分 − 4.0) / 1.0, 0, 1) × 100      # 缺失给中性 70
销量分 = log(1 + 销量) / log(1 + 最大销量) × 100        # 对数压缩头部效应
性价比 = 0.50×价格分 + 0.25×评分分 + 0.25×销量分
```

* **推荐徽章规则**：排序第一 → `全网最低价`；评分最高 → `性价比之选`；销量最高 → `销量爆款`；
  店铺评分 ≥ 4.85 的最高者 → `口碑之选`；各平台内部最低价 → `XX平台低价`。

### 4.3 价格趋势模型

[`build_price_trend`](price_compare/processing/analyze.py) 为每件商品生成截至当天的 30 天序列：
以商品 ID 派生稳定随机种子，使用**均值回复随机游走**（历史均价略高于当前价）+
1–2 个促销 V 型脉冲，最后一天严格锚定采集到的当前价。同一商品多次运行趋势一致，
图表末端与表格价格完全吻合。接入真实数据时，将该函数替换为历史价格表查询即可，前端无需改动。

### 4.4 平台横向统计与多商品对比

* `platform_summary`：每个平台的样本数、最低/平均/中位价、总销量、平均店铺评分；
* `compare_products(ids)`：输出最多 3 件商品的价格、折扣、销量、评分、性价比、
  30 天最低/最高/涨跌幅与迷你走势序列，供网页对比弹窗逐行标注最优项 ★。

---

## 五、数据可视化方案

可视化分三层，全部为**自研轻量方案，无 ECharts/CDN 依赖**：

| 形式 | 实现 | 内容 |
|---|---|---|
| 终端表格 | `cli.render_table`（中文宽字符对齐） | 排名、平台、截断标题、价格/原价、销量、评分、性价比分、徽章；附清洗汇总与平台统计 |
| 演示网页 | `web/static/app.js` 手写 SVG | KPI 卡片、4 张推荐卡、清洗管道条、3 张交互图、可筛选排序表、对比抽屉/弹窗 |
| 单文件 HTML 报告 | `visualize/report.py` 把 CSS/JS 内联并注入 `window.__INITIAL_DATA__` | 与网页完全相同的渲染，离线可打开、可分发 |

网页中的三张核心图表：

1. **平台价格横向对比柱状图**：每个平台两根柱（浅色=最低价、深色=平均价），
   柱顶数值、样本数与平均评分，一眼看出平台价差与定位；
2. **近 30 天价格趋势多折线图**：默认选取全网最低、性价比最高、销量冠军及各平台最低价等
   ≤6 个代表商品；图例可点击显隐；采样点与末端均有原生 `<title>` 悬浮提示；
3. **价格-评分-销量气泡图**：X 轴价格、Y 轴店铺评分、气泡面积映射销量、颜色区分平台，
   用于发现「低价高评分高销量」的性价比洼地。

商品表支持关键词二次筛选、勾选最多 3 件加入底部悬浮对比栏；对比弹窗按维度逐行横向排列，
自动用 ★ 标注该行最优值，并为每件商品渲染 30 天走势迷你折线（sparkline）。

---

## 六、命令行手册

```
python -m price_compare search [关键词] [选项]
  --example                 运行内置示例（无线蓝牙耳机）
  --platforms jd,taobao,pdd 选择平台（默认全部，逗号分隔）
  --limit N                 每平台采集条数 1–30（默认 8）
  --mode simulated|live     离线模拟（默认）/ 真实 HTTP 抓取（最佳努力）
  --format table|json|csv  输出格式（默认 table）
  --output, -o FILE         输出到文件（CSV 带 BOM，Excel 直接打开不乱码）
  --html FILE               同时生成单文件可视化 HTML 报告

python -m price_compare web [--host 127.0.0.1] [--port 8000]
python -m price_compare --version
```

退出码：`0` 成功；`2` 参数/数据源错误（如平台名非法、关键词为空）；Web API 错误以 JSON
`{"error": "..."}` 与对应 HTTP 状态码返回。

---

## 七、演示网页与脚本的联动方式

1. 浏览器打开页面 → 前端请求 `GET /api/example` → 服务端执行
   `python -m price_compare search --example --format json` → 渲染初始数据与结果示例；
2. 输入关键词、勾选平台、点击「开始采集对比」→ `GET /api/search?keyword=...&platforms=...`
   → 服务端用 `subprocess` 在项目根目录现场运行对应的 CLI 搜索命令（90s 超时，自动注入
   `PYTHONPATH`）→ 前端用返回的 JSON 全量重绘；
3. 页面顶部深色命令行实时展示本次实际执行的 CLI 命令，可一键复制到终端复现；
4. 也可以完全不启动服务：CLI 加 `--html report.html` 得到同样的可视化报告。

---

## 八、测试与验证记录

* 全部 Python 文件 `py_compile` 通过，`app.js` 通过 `node --check`；
* CLI 三种格式（table/json/csv）与 HTML 报告均实际运行验证；示例稳定输出
  `raw=30 → clean=24（精确去重 3 / 近似去重 3）`，趋势序列 30 个点且末日价格锚定当前价；
* Web 服务 `/`、`/app.js`、`/api/example`、`/api/search` 均返回 200/正确 JSON；
* 浏览器实测通过：初始 24 行表格 + 3 张 SVG 图表渲染、输入「机械键盘」现场重跑、
  勾选两件商品打开横向对比弹窗（10 个对比维度、双商品列）均正常，控制台无报错；
* `--mode live --platforms jd` 在当前沙箱网络下可获取搜索页但解析为空（页面 JS 渲染），
  工具按设计返回清晰的风控/降级提示，不产生伪造数据。
