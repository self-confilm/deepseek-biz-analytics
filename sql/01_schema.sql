-- ============================================================================
-- 商业数据仓库 DDL (Star Schema for Public Commercial & Macro Data)
-- 数据来源: US SEC EDGAR XBRL Company Facts API + World Bank Open Data API
-- 货币单位: 财报金额统一标准化为 百万美元 (USD Millions, musd)
-- ============================================================================

PRAGMA foreign_keys = ON;

-- 1. 企业维度表
CREATE TABLE IF NOT EXISTS dim_company (
    company_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker                TEXT NOT NULL UNIQUE,
    cik                   TEXT NOT NULL UNIQUE,
    company_name          TEXT NOT NULL,
    company_name_cn       TEXT NOT NULL,
    sector                TEXT NOT NULL,
    business_model        TEXT NOT NULL,
    fiscal_year_end_month INTEGER NOT NULL
);

-- 2. 年度财报事实表 (10-K 官方审计口径)
CREATE TABLE IF NOT EXISTS fact_financial_annual (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker                    TEXT NOT NULL,
    fiscal_year               INTEGER NOT NULL,
    period_end_date           TEXT NOT NULL,
    filed_date                TEXT,
    revenue_musd              REAL,
    cost_of_revenue_musd      REAL,
    gross_profit_musd         REAL,
    rd_expense_musd           REAL,
    operating_income_musd     REAL,
    net_income_musd           REAL,
    operating_cash_flow_musd  REAL,
    capex_musd                REAL,
    free_cash_flow_musd       REAL,
    total_assets_musd         REAL,
    total_liabilities_musd    REAL,
    stockholders_equity_musd  REAL,
    cash_and_equivalents_musd REAL,
    data_source               TEXT NOT NULL DEFAULT 'SEC_EDGAR_10K',
    UNIQUE(ticker, fiscal_year),
    FOREIGN KEY (ticker) REFERENCES dim_company(ticker)
);

-- 3. 季度财报事实表 (10-Q/10-K 单季口径，用于季节性与近期动能追踪)
CREATE TABLE IF NOT EXISTS fact_financial_quarterly (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker                TEXT NOT NULL,
    period_end_date       TEXT NOT NULL,
    calendar_year         INTEGER NOT NULL,
    calendar_quarter      INTEGER NOT NULL CHECK (calendar_quarter BETWEEN 1 AND 4),
    revenue_musd          REAL,
    operating_income_musd REAL,
    net_income_musd       REAL,
    filed_date            TEXT,
    data_source           TEXT NOT NULL DEFAULT 'SEC_EDGAR_10Q_10K',
    UNIQUE(ticker, period_end_date),
    FOREIGN KEY (ticker) REFERENCES dim_company(ticker)
);

-- 4. 宏观经济环境事实表 (World Bank Open Data API)
CREATE TABLE IF NOT EXISTS fact_macro_worldbank (
    id                               INTEGER PRIMARY KEY AUTOINCREMENT,
    country_code                     TEXT NOT NULL,
    country_name                     TEXT NOT NULL,
    year                             INTEGER NOT NULL,
    gdp_growth_pct                   REAL,
    cpi_inflation_pct                REAL,
    household_consumption_growth_pct REAL,
    gdp_current_tusd                 REAL,
    data_source                      TEXT NOT NULL DEFAULT 'WORLD_BANK_API',
    UNIQUE(country_code, year)
);

-- 5. ETL 数据质量审计日志表
CREATE TABLE IF NOT EXISTS etl_audit_log (
    run_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_timestamp    TEXT NOT NULL,
    source_name      TEXT NOT NULL,
    records_loaded   INTEGER NOT NULL,
    completeness_pct REAL,
    notes            TEXT
);

-- 分析加速索引
CREATE INDEX IF NOT EXISTS idx_annual_ticker_year ON fact_financial_annual(ticker, fiscal_year);
CREATE INDEX IF NOT EXISTS idx_annual_year ON fact_financial_annual(fiscal_year);
CREATE INDEX IF NOT EXISTS idx_quarterly_ticker_date ON fact_financial_quarterly(ticker, period_end_date);
CREATE INDEX IF NOT EXISTS idx_macro_country_year ON fact_macro_worldbank(country_code, year);
