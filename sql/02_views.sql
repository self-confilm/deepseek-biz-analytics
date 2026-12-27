-- ============================================================================
-- 商业分析语义层视图 (Semantic Layer Views)
-- 供 DeepSeek Function Calling 与 Python 分析模块直接复用
-- ============================================================================

DROP VIEW IF EXISTS vw_company_financial_metrics;
CREATE VIEW vw_company_financial_metrics AS
WITH base AS (
    SELECT
        f.ticker,
        c.company_name,
        c.company_name_cn,
        c.sector,
        c.business_model,
        f.fiscal_year,
        f.period_end_date,
        f.revenue_musd,
        f.cost_of_revenue_musd,
        f.gross_profit_musd,
        f.rd_expense_musd,
        f.operating_income_musd,
        f.net_income_musd,
        f.operating_cash_flow_musd,
        f.capex_musd,
        f.free_cash_flow_musd,
        f.total_assets_musd,
        f.total_liabilities_musd,
        f.stockholders_equity_musd,
        f.cash_and_equivalents_musd,
        LAG(f.revenue_musd) OVER (PARTITION BY f.ticker ORDER BY f.fiscal_year) AS prev_revenue_musd,
        LAG(f.net_income_musd) OVER (PARTITION BY f.ticker ORDER BY f.fiscal_year) AS prev_net_income_musd,
        LAG(f.operating_income_musd) OVER (PARTITION BY f.ticker ORDER BY f.fiscal_year) AS prev_op_income_musd,
        LAG(f.total_assets_musd) OVER (PARTITION BY f.ticker ORDER BY f.fiscal_year) AS prev_total_assets_musd,
        LAG(f.stockholders_equity_musd) OVER (PARTITION BY f.ticker ORDER BY f.fiscal_year) AS prev_equity_musd
    FROM fact_financial_annual f
    JOIN dim_company c ON f.ticker = c.ticker
)
SELECT
    ticker,
    company_name,
    company_name_cn,
    sector,
    business_model,
    fiscal_year,
    period_end_date,
    ROUND(revenue_musd, 1) AS revenue_musd,
    ROUND(gross_profit_musd, 1) AS gross_profit_musd,
    ROUND(rd_expense_musd, 1) AS rd_expense_musd,
    ROUND(operating_income_musd, 1) AS operating_income_musd,
    ROUND(net_income_musd, 1) AS net_income_musd,
    ROUND(operating_cash_flow_musd, 1) AS operating_cash_flow_musd,
    ROUND(capex_musd, 1) AS capex_musd,
    ROUND(free_cash_flow_musd, 1) AS free_cash_flow_musd,
    ROUND(total_assets_musd, 1) AS total_assets_musd,
    ROUND(stockholders_equity_musd, 1) AS stockholders_equity_musd,
    -- 增长率指标
    CASE WHEN prev_revenue_musd > 0
         THEN ROUND((revenue_musd - prev_revenue_musd) * 100.0 / prev_revenue_musd, 2)
    END AS revenue_yoy_pct,
    CASE WHEN prev_net_income_musd > 0
         THEN ROUND((net_income_musd - prev_net_income_musd) * 100.0 / prev_net_income_musd, 2)
    END AS net_income_yoy_pct,
    -- 盈利能力与成本结构
    CASE WHEN revenue_musd > 0
         THEN ROUND(gross_profit_musd * 100.0 / revenue_musd, 2)
    END AS gross_margin_pct,
    CASE WHEN revenue_musd > 0
         THEN ROUND(operating_income_musd * 100.0 / revenue_musd, 2)
    END AS operating_margin_pct,
    CASE WHEN revenue_musd > 0
         THEN ROUND(net_income_musd * 100.0 / revenue_musd, 2)
    END AS net_margin_pct,
    CASE WHEN revenue_musd > 0 AND rd_expense_musd IS NOT NULL
         THEN ROUND(rd_expense_musd * 100.0 / revenue_musd, 2)
    END AS rd_intensity_pct,
    CASE WHEN revenue_musd > 0 AND capex_musd IS NOT NULL
         THEN ROUND(capex_musd * 100.0 / revenue_musd, 2)
    END AS capex_intensity_pct,
    -- 现金流质量
    CASE WHEN net_income_musd > 0 AND operating_cash_flow_musd IS NOT NULL
         THEN ROUND(operating_cash_flow_musd * 100.0 / net_income_musd, 2)
    END AS ocf_to_ni_pct,
    CASE WHEN revenue_musd > 0 AND free_cash_flow_musd IS NOT NULL
         THEN ROUND(free_cash_flow_musd * 100.0 / revenue_musd, 2)
    END AS fcf_margin_pct,
    -- 资本效率与杜邦三因子 (采用期初期末平均资产/权益，首年回退期末口径)
    CASE WHEN COALESCE((total_assets_musd + prev_total_assets_musd) / 2.0, total_assets_musd) > 0
         THEN ROUND(revenue_musd / COALESCE((total_assets_musd + prev_total_assets_musd) / 2.0, total_assets_musd), 3)
    END AS asset_turnover,
    CASE WHEN COALESCE((stockholders_equity_musd + prev_equity_musd) / 2.0, stockholders_equity_musd) > 0
         THEN ROUND(
             COALESCE((total_assets_musd + prev_total_assets_musd) / 2.0, total_assets_musd) /
             COALESCE((stockholders_equity_musd + prev_equity_musd) / 2.0, stockholders_equity_musd),
             3
         )
    END AS equity_multiplier,
    CASE WHEN COALESCE((stockholders_equity_musd + prev_equity_musd) / 2.0, stockholders_equity_musd) > 0
         THEN ROUND(
             net_income_musd * 100.0 /
             COALESCE((stockholders_equity_musd + prev_equity_musd) / 2.0, stockholders_equity_musd),
             2
         )
    END AS roe_pct,
    CASE WHEN total_assets_musd > 0
         THEN ROUND(total_liabilities_musd * 100.0 / total_assets_musd, 2)
    END AS debt_to_assets_pct
FROM base;

-- 2. 行业板块年度聚合视图 (叠加美国与全球宏观背景)
DROP VIEW IF EXISTS vw_sector_macro_benchmark;
CREATE VIEW vw_sector_macro_benchmark AS
SELECT
    m.sector,
    m.fiscal_year,
    COUNT(DISTINCT m.ticker) AS company_count,
    ROUND(SUM(m.revenue_musd), 1) AS sector_total_revenue_musd,
    ROUND(SUM(m.net_income_musd), 1) AS sector_total_net_income_musd,
    ROUND(SUM(m.capex_musd), 1) AS sector_total_capex_musd,
    ROUND(AVG(m.revenue_yoy_pct), 2) AS avg_revenue_yoy_pct,
    ROUND(AVG(m.gross_margin_pct), 2) AS avg_gross_margin_pct,
    ROUND(AVG(m.net_margin_pct), 2) AS avg_net_margin_pct,
    ROUND(AVG(m.fcf_margin_pct), 2) AS avg_fcf_margin_pct,
    ROUND(AVG(m.roe_pct), 2) AS avg_roe_pct,
    usa.gdp_growth_pct AS usa_gdp_growth_pct,
    usa.cpi_inflation_pct AS usa_cpi_inflation_pct,
    usa.household_consumption_growth_pct AS usa_consumption_growth_pct,
    wld.gdp_growth_pct AS world_gdp_growth_pct
FROM vw_company_financial_metrics m
LEFT JOIN fact_macro_worldbank usa
       ON usa.country_code = 'USA' AND usa.year = m.fiscal_year
LEFT JOIN fact_macro_worldbank wld
       ON wld.country_code = 'WLD' AND wld.year = m.fiscal_year
GROUP BY m.sector, m.fiscal_year;
