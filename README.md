# DeepSeek 驱动的公开商业数据 SQL + Python 智能分析与报告生成系统

基于 **US SEC EDGAR 官方审计财报 API** 与 **World Bank Open Data 宏观经济 API**，构建「公开数据实时 ETL → SQLite 星型商业数仓 → 8 套深度商业 SQL → Python 统计建模与可视化 → **DeepSeek Function Calling 自主查库写报告**」的端到端商业数据分析应用。

- **真实公开商业数据**：覆盖全球 8 家标杆巨头（**AAPL、MSFT、NVDA、AMZN、GOOGL、META、WMT、COST**）2019–2026 官方 10-K/10-Q 财报（核心字段完整度 **99.38%**）与美国/全球/中国宏观指标。
- **DeepSeek Function Calling + 只读 SQL 安全护栏**：基于 OpenAI 兼容协议接入 `deepseek-chat`（亦兼容本地 Ollama），让大模型自主编写并执行只读 SQL、调取 Python 建模指标，自动输出高管级 Markdown 与单文件内嵌图表的 HTML 商业报告，同时支持命令行自然语言交互式查库问答（`--ask`）。

---

## 系统架构

```mermaid
flowchart LR
    A["公开商业数据 API<br/>SEC EDGAR + World Bank"] --> B["Python ETL<br/>XBRL多标签对齐 / 财年日历化 / Q4反推"]
    B --> C[("SQLite 星型商业数仓<br/>dim_company / fact_annual / fact_quarterly / fact_macro")]
    C --> D["8 套商业分析 SQL<br/>窗口函数 / CTE / 杜邦 / 宏观联查"]
    C --> E["Python 统计建模与制图<br/>K-Means / Spearman / 趋势回测 / 4张高清图"]
    D --> F["DeepSeek Function Calling 智能体<br/>只读SQL安全校验 + 多轮Tool Calling"]
    E --> F
    F --> G["商业分析报告输出<br/>Markdown + 自包含HTML(可导出PDF)"]
```

---

## 核心商业分析亮点与可视化预览

| 分析维度 | 技术实现 | 核心商业发现（2019–2026 真实公开数据） |
| :--- | :--- | :--- |
| **营收与利润池剪刀差** | SQL `DENSE_RANK` + 窗口占比 | 2025 年亚马逊（\$716.9B）首次反超沃尔玛（\$713.2B）；科技板块以 69.3% 营收占比拿走 **95.3%** 净利润池 |
| **杜邦三因子 & 商业模式聚类** | SQL 杜邦视图 + `KMeans(k=3)` | 轮廓系数 `0.454`，自动识别 AI 算力爆发型 / 科技平台高毛利重投入型 / 高周转零售型；资产周转率与净利率呈显著负相关（Spearman ρ = -0.707, p < 0.001） |
| **AI 资本开支军备竞赛** | SQL `LAG()` 同比 + 现金流审计 | 2025 年四大云/AI 巨头合计 CapEx 达 **\$357.5B**；亚马逊 CapEx/OCF 高达 94.48%，短期 FCF 利润率被压缩至 1.07% |
| **增长质量评分 & 样本外回测** | `MinMaxScaler` + 对数线性回归 | 英伟达以 **88.0 分**居首；模型对 2026 已披露年报样本外回测偏差仅 AAPL `+0.45%`、MSFT `+2.74%`、COST `-4.67%` |

### 1. 营收规模与科技/零售利润池剪刀差
![2025年营收规模与利润池剪刀差](output/charts/01_revenue_profit_pool.png)

### 2. 杜邦核心驱动象限与 K-Means 商业模式聚类
![2025年杜邦核心驱动象限与K-Means商业模式聚类](output/charts/02_dupont_and_clusters.png)

### 3. AI 资本开支军备竞赛与自由现金流挤压效应
![2021-2025 AI资本开支军备竞赛与自由现金流挤压](output/charts/03_ai_capex_vs_fcf.png)

### 4. 企业增长质量综合评分与宏观周期韧性
![增长质量综合评分与宏观周期韧性](output/charts/04_growth_score_and_forecast.png)

---

## 项目目录结构

```text
deepseek-biz-analytics/
├── README.md                          # 项目文档与架构说明
├── requirements.txt                   # Python 依赖清单
├── .env.example                       # DeepSeek / Ollama / SEC API 配置模板
├── .gitignore                         # 排除本地缓存与敏感密钥
├── sql/
│   ├── 01_schema.sql                  # 星型商业数仓 DDL（维表、事实表、审计表与索引）
│   ├── 02_views.sql                   # 语义层分析视图（YoY、利润率、杜邦三因子、行业宏观基准）
│   └── 03_commercial_queries.sql      # 8 套商业专题 SQL（CTE、窗口函数、跨源联查、季节性指数）
├── src/
│   ├── config.py                      # 企业 CIK 清单、XBRL 标签优先级映射与接口配置
│   ├── etl_public_data.py             # SEC EDGAR + World Bank 公开 API ETL 与质量审计
│   ├── sql_analytics.py               # SQL 批量执行器 + DeepSeek 只读 SQL 安全校验护栏
│   ├── python_modeling.py             # K-Means 聚类、Spearman 检验、趋势回测与 300 DPI 中文制图
│   ├── deepseek_agent.py              # DeepSeek Function Calling 多轮工具调用智能体（含离线验证模式）
│   └── run_pipeline.py                # 统一 CLI 入口（全流程运行 / --ask 问答 / HTML 报告渲染）
├── data/
│   └── commercial_dw.db               # 已构建好的 SQLite 商业数据仓库（可直接离线复用）
└── output/
    ├── charts/                        # 4 张 300 DPI 高清中文商业图表
    ├── sql_exports/                   # 8 套商业 SQL 导出的 CSV 与 JSON
    ├── agent_tool_trace.json          # DeepSeek 工具调用与 SQL 执行审计轨迹
    ├── commercial_report.md           # Markdown 格式商业分析报告
    └── commercial_report.html         # 单文件自包含 HTML 商业报告（支持浏览器直接打开/导出 PDF）
```

---

## 快速开始

### 1. 安装依赖
```powershell
pip install -r requirements.txt
```

### 2. 配置 DeepSeek API Key（Windows PowerShell）
```powershell
$env:DEEPSEEK_API_KEY  = "sk-你的DeepSeek密钥"
$env:DEEPSEEK_BASE_URL = "https://api.deepseek.com"
$env:DEEPSEEK_MODEL    = "deepseek-chat"
```
> 若使用本地 Ollama 或第三方兼容平台，只需修改 `DEEPSEEK_BASE_URL` 与 `DEEPSEEK_MODEL`（详见 `.env.example`）。

### 3. 一键运行端到端分析与报告生成
```powershell
# 默认复用本地 commercial_dw.db（零联网），由 DeepSeek 自动调用 SQL + Python 生成 MD 与 HTML 报告
python -m src.run_pipeline

# 在浏览器打开单文件图文商业报告（Ctrl+P 可导出 PDF）
Start-Process '.\output\commercial_report.html'
```

### 4. 自然语言交互式查库问答（DeepSeek 自动写 SQL）
```powershell
python -m src.run_pipeline --ask "对比亚马逊和沃尔玛近三年自由现金流与资本开支变化，并给出经营建议"
```

### 5. 其他常用模式
```powershell
# 离线零费用全真验证模式（不消耗 DeepSeek API 额度）
python -m src.run_pipeline --offline

# 重新联网拉取最新 SEC EDGAR 与 World Bank 公开数据并刷新数仓
python -m src.run_pipeline --refresh-api
```

---

## 数据安全与合规说明
- **只读 SQL 护栏**：`src/sql_analytics.py` 对 DeepSeek 生成的每一条 SQL 强制执行只读校验（仅允许单条 `SELECT` / `WITH` 语句并以 SQLite `mode=ro` 只读连接打开），防止任何写操作或结构破坏。
- **密钥隔离**：所有 API Key 均通过环境变量读取，`.gitignore` 已屏蔽 `.env` 文件，切勿将真实密钥提交到代码仓库。
