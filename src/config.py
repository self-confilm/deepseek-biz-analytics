"""全局配置：公开商业数据源、8家全球标杆企业清单与 DeepSeek 接口参数。"""

from pathlib import Path
import os

try:
    from dotenv import load_dotenv
    _root = Path(__file__).resolve().parent.parent
    # 优先加载当前项目 .env，若未配置则自动兼容本地已有 DeepSeek 项目 .env
    if (_root / ".env").exists():
        load_dotenv(_root / ".env", override=False)
    elif (_root.parent / "game-design-rag-agent" / ".env").exists():
        load_dotenv(_root.parent / "game-design-rag-agent" / ".env", override=False)
except Exception:
    pass

# 路径配置
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = PROJECT_ROOT / "sql"
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "commercial_dw.db"
OUTPUT_DIR = PROJECT_ROOT / "output"
CHARTS_DIR = OUTPUT_DIR / "charts"
SQL_EXPORTS_DIR = OUTPUT_DIR / "sql_exports"

# SEC EDGAR 公开接口配置（官方要求规范 User-Agent）
SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT",
    "AntigravityCommercialAnalytics/1.0 (commercial.research@example.com)",
)
SEC_COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# World Bank Open Data 公开宏观接口配置
WORLD_BANK_URL = (
    "https://api.worldbank.org/v2/country/{countries}/indicator/{indicator}"
    "?date=2019:2025&format=json&per_page=200"
)

# DeepSeek API 配置（兼容 OpenAI SDK 协议）
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip()

# 分析时间窗口（完整对齐商业年度 2019-2025，同时保留已发布的 2026 财年/季度数据）
START_YEAR = 2019
END_YEAR = 2026
UNIFIED_BENCHMARK_YEAR = 2025

# 8 家全球标杆上市商业巨头（覆盖科技/AI平台与全球零售两大商业板块）
COMPANIES = [
    {
        "ticker": "AAPL",
        "cik": "0000320193",
        "company_name": "Apple Inc.",
        "company_name_cn": "苹果公司",
        "sector": "科技与AI平台",
        "business_model": "消费硬件与生态服务",
        "fiscal_year_end_month": 9,
    },
    {
        "ticker": "MSFT",
        "cik": "0000789019",
        "company_name": "Microsoft Corp.",
        "company_name_cn": "微软公司",
        "sector": "科技与AI平台",
        "business_model": "企业云与生产力软件",
        "fiscal_year_end_month": 6,
    },
    {
        "ticker": "NVDA",
        "cik": "0001045810",
        "company_name": "NVIDIA Corp.",
        "company_name_cn": "英伟达",
        "sector": "科技与AI平台",
        "business_model": "AI算力基础设施",
        "fiscal_year_end_month": 1,
    },
    {
        "ticker": "AMZN",
        "cik": "0001018724",
        "company_name": "Amazon.com Inc.",
        "company_name_cn": "亚马逊",
        "sector": "科技与AI平台",
        "business_model": "全球电商与云计算(AWS)",
        "fiscal_year_end_month": 12,
    },
    {
        "ticker": "GOOGL",
        "cik": "0001652044",
        "company_name": "Alphabet Inc.",
        "company_name_cn": "谷歌母公司(Alphabet)",
        "sector": "科技与AI平台",
        "business_model": "数字广告与云/AI生态",
        "fiscal_year_end_month": 12,
    },
    {
        "ticker": "META",
        "cik": "0001326801",
        "company_name": "Meta Platforms Inc.",
        "company_name_cn": "Meta平台",
        "sector": "科技与AI平台",
        "business_model": "社交网络与精准广告",
        "fiscal_year_end_month": 12,
    },
    {
        "ticker": "WMT",
        "cik": "0000104169",
        "company_name": "Walmart Inc.",
        "company_name_cn": "沃尔玛",
        "sector": "全球零售与消费",
        "business_model": "全渠道大众零售",
        "fiscal_year_end_month": 1,
    },
    {
        "ticker": "COST",
        "cik": "0000909832",
        "company_name": "Costco Wholesale Corp.",
        "company_name_cn": "开市客(Costco)",
        "sector": "全球零售与消费",
        "business_model": "会员制仓储零售",
        "fiscal_year_end_month": 8,
    },
]

# World Bank 宏观商业环境指标映射
WORLD_BANK_COUNTRIES = {
    "USA": "美国",
    "WLD": "全球",
    "CHN": "中国",
}

WORLD_BANK_INDICATORS = {
    "gdp_growth_pct": "NY.GDP.MKTP.KD.ZG",
    "cpi_inflation_pct": "FP.CPI.TOTL.ZG",
    "household_consumption_growth_pct": "NE.CON.PRVT.KD.ZG",
    "gdp_current_tusd": "NY.GDP.MKTP.CD",  # 将除以 1e12 转为万亿美元
}

# SEC XBRL 会计科目多标签兼容优先级映射（处理跨企业、跨年度 US-GAAP 准则切换）
XBRL_TAG_MAP = {
    # 流量科目 (duration: 年报 ~330-385 天，季报 ~75-105 天)
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ],
    "cost_of_revenue": [
        "CostOfGoodsAndServicesSold",
        "CostOfRevenue",
        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        "CostOfGoodsSold",
    ],
    "gross_profit": [
        "GrossProfit",
    ],
    "rd_expense": [
        "ResearchAndDevelopmentExpense",
        "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
        "TechnologyAndContentExpense",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
    ],
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PropertyPlantAndEquipmentAdditions",
    ],
    # 存量科目 (instant: 资产负债表期末时点)
    "total_assets": [
        "Assets",
    ],
    "total_liabilities": [
        "Liabilities",
    ],
    "stockholders_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
}

FLOW_METRICS = {
    "revenue",
    "cost_of_revenue",
    "gross_profit",
    "rd_expense",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "capex",
}

INSTANT_METRICS = {
    "total_assets",
    "total_liabilities",
    "stockholders_equity",
    "cash_and_equivalents",
}
