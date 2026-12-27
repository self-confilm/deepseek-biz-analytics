-- ============================================================================
-- 8 套核心商业数据分析 SQL 查询库
-- 技术覆盖: CTE、多表 JOIN、窗口函数 (RANK/LAG/SUM OVER/AVG OVER)、
--           杜邦三因子拆解、跨源宏观超额增长、单季同比与季节性指数
-- 每个查询以 `-- @name: <query_id>` 标记，供 Python 分析引擎与 DeepSeek 调用
-- ============================================================================

-- @name: q1_latest_leaderboard
-- @desc: 统一完整商业年度 (2025) 8家标杆企业全维经营排行榜与营收/利润份额占比
WITH ranked AS (
    SELECT
        ticker,
        company_name_cn,
        sector,
        business_model,
        fiscal_year,
        period_end_date,
        revenue_musd,
        net_income_musd,
        free_cash_flow_musd,
        revenue_yoy_pct,
        gross_margin_pct,
        operating_margin_pct,
        net_margin_pct,
        roe_pct,
        ROUND(revenue_musd * 100.0 / SUM(revenue_musd) OVER (), 2) AS revenue_share_pct,
        ROUND(net_income_musd * 100.0 / SUM(net_income_musd) OVER (), 2) AS profit_share_pct,
        DENSE_RANK() OVER (ORDER BY revenue_musd DESC) AS rev_rank,
        DENSE_RANK() OVER (ORDER BY net_income_musd DESC) AS profit_rank,
        DENSE_RANK() OVER (PARTITION BY sector ORDER BY net_margin_pct DESC) AS sector_margin_rank
    FROM vw_company_financial_metrics
    WHERE fiscal_year = 2025
)
SELECT *
FROM ranked
ORDER BY profit_rank ASC;

-- @name: q2_growth_trajectory_and_momentum
-- @desc: 2019-2025 长期扩张倍数、3年滚动均值与近2年AI周期增长加速度对比
WITH yearly AS (
    SELECT
        ticker,
        company_name_cn,
        sector,
        fiscal_year,
        revenue_musd,
        net_income_musd,
        revenue_yoy_pct,
        ROUND(AVG(revenue_yoy_pct) OVER (
            PARTITION BY ticker
            ORDER BY fiscal_year
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ), 2) AS rolling_3y_rev_yoy_pct
    FROM vw_company_financial_metrics
    WHERE fiscal_year BETWEEN 2019 AND 2025
),
summary AS (
    SELECT
        ticker,
        company_name_cn,
        sector,
        MAX(CASE WHEN fiscal_year = 2019 THEN revenue_musd END) AS rev_2019_musd,
        MAX(CASE WHEN fiscal_year = 2022 THEN revenue_musd END) AS rev_2022_musd,
        MAX(CASE WHEN fiscal_year = 2025 THEN revenue_musd END) AS rev_2025_musd,
        MAX(CASE WHEN fiscal_year = 2019 THEN net_income_musd END) AS ni_2019_musd,
        MAX(CASE WHEN fiscal_year = 2025 THEN net_income_musd END) AS ni_2025_musd,
        ROUND(AVG(CASE WHEN fiscal_year BETWEEN 2020 AND 2022 THEN revenue_yoy_pct END), 2) AS avg_yoy_2020_2022_pct,
        ROUND(AVG(CASE WHEN fiscal_year BETWEEN 2023 AND 2025 THEN revenue_yoy_pct END), 2) AS avg_yoy_2023_2025_pct,
        MAX(CASE WHEN fiscal_year = 2025 THEN rolling_3y_rev_yoy_pct END) AS latest_rolling_3y_yoy_pct
    FROM yearly
    GROUP BY ticker, company_name_cn, sector
)
SELECT
    ticker,
    company_name_cn,
    sector,
    rev_2019_musd,
    rev_2025_musd,
    ROUND(rev_2025_musd / NULLIF(rev_2019_musd, 0), 2) AS rev_multiple_6y,
    ni_2019_musd,
    ni_2025_musd,
    ROUND(ni_2025_musd / NULLIF(ni_2019_musd, 0), 2) AS ni_multiple_6y,
    avg_yoy_2020_2022_pct,
    avg_yoy_2023_2025_pct,
    ROUND(avg_yoy_2023_2025_pct - avg_yoy_2020_2022_pct, 2) AS momentum_acceleration_pp,
    latest_rolling_3y_yoy_pct
FROM summary
ORDER BY rev_multiple_6y DESC;

-- @name: q3_dupont_decomposition
-- @desc: 2025 年度杜邦三因子拆解 (ROE = 净利率 × 资产周转率 × 权益乘数) 与商业模式归因
SELECT
    ticker,
    company_name_cn,
    sector,
    business_model,
    fiscal_year,
    net_margin_pct,
    asset_turnover,
    equity_multiplier,
    roe_pct,
    ROUND(net_margin_pct * asset_turnover * equity_multiplier, 2) AS dupont_reconstructed_roe_pct,
    debt_to_assets_pct,
    CASE
        WHEN equity_multiplier >= 4.0 THEN '资本结构与高ROE协同驱动'
        WHEN net_margin_pct >= 45 AND asset_turnover >= 1.0 THEN '超高利润×高周转双引擎驱动'
        WHEN net_margin_pct >= 25 AND asset_turnover < 1.2 THEN '高利润率护城河驱动'
        WHEN asset_turnover >= 2.0 AND net_margin_pct < 10 THEN '高周转供应链驱动'
        ELSE '均衡复合驱动'
    END AS dupont_archetype
FROM vw_company_financial_metrics
WHERE fiscal_year = 2025
ORDER BY roe_pct DESC;

-- @name: q4_ai_capex_and_rd_arms_race
-- @desc: 2022-2025 研发投入强度与 AI 资本开支 (CapEx) 军备竞赛追踪
WITH capex_trend AS (
    SELECT
        ticker,
        company_name_cn,
        sector,
        fiscal_year,
        revenue_musd,
        rd_expense_musd,
        rd_intensity_pct,
        capex_musd,
        capex_intensity_pct,
        operating_cash_flow_musd,
        ROUND(capex_musd * 100.0 / NULLIF(operating_cash_flow_musd, 0), 2) AS capex_to_ocf_pct,
        LAG(capex_musd) OVER (PARTITION BY ticker ORDER BY fiscal_year) AS prev_capex_musd
    FROM vw_company_financial_metrics
    WHERE fiscal_year BETWEEN 2021 AND 2025
)
SELECT
    ticker,
    company_name_cn,
    sector,
    fiscal_year,
    rd_expense_musd,
    rd_intensity_pct,
    capex_musd,
    capex_intensity_pct,
    capex_to_ocf_pct,
    CASE WHEN prev_capex_musd > 0
         THEN ROUND((capex_musd - prev_capex_musd) * 100.0 / prev_capex_musd, 2)
    END AS capex_yoy_pct
FROM capex_trend
WHERE fiscal_year BETWEEN 2022 AND 2025
ORDER BY fiscal_year DESC, capex_musd DESC;

-- @name: q5_cashflow_quality_audit
-- @desc: 2023-2025 三年平均盈利含金量 (OCF/NI)、自由现金流利润率与抗风险资产质量审计
SELECT
    m.ticker,
    m.company_name_cn,
    m.sector,
    ROUND(AVG(m.ocf_to_ni_pct), 2) AS avg_3y_ocf_to_ni_pct,
    ROUND(AVG(m.fcf_margin_pct), 2) AS avg_3y_fcf_margin_pct,
    ROUND(SUM(m.free_cash_flow_musd), 1) AS cum_3y_fcf_musd,
    ROUND(AVG(m.capex_intensity_pct), 2) AS avg_3y_capex_intensity_pct,
    MAX(CASE WHEN m.fiscal_year = 2025 THEN f.cash_and_equivalents_musd END) AS latest_cash_musd,
    ROUND(
        MAX(CASE WHEN m.fiscal_year = 2025 THEN f.cash_and_equivalents_musd END) * 100.0 /
        NULLIF(MAX(CASE WHEN m.fiscal_year = 2025 THEN f.total_assets_musd END), 0),
        2
    ) AS cash_to_assets_pct
FROM vw_company_financial_metrics m
JOIN fact_financial_annual f
  ON m.ticker = f.ticker AND m.fiscal_year = f.fiscal_year
WHERE m.fiscal_year BETWEEN 2023 AND 2025
GROUP BY m.ticker, m.company_name_cn, m.sector
ORDER BY cum_3y_fcf_musd DESC;

-- @name: q6_macro_resilience_join
-- @desc: 跨源多表联查 (SEC 财报 JOIN World Bank 宏观数据)：各板块相对美国GDP与通胀的超额增长韧性
SELECT
    b.fiscal_year,
    b.sector,
    b.company_count,
    b.sector_total_revenue_musd,
    b.sector_total_net_income_musd,
    b.avg_revenue_yoy_pct,
    b.avg_net_margin_pct,
    b.usa_gdp_growth_pct,
    b.usa_cpi_inflation_pct,
    b.usa_consumption_growth_pct,
    CASE WHEN b.usa_gdp_growth_pct IS NOT NULL
         THEN ROUND(b.avg_revenue_yoy_pct - b.usa_gdp_growth_pct, 2)
    END AS growth_alpha_vs_usa_gdp_pp,
    CASE WHEN b.usa_cpi_inflation_pct IS NOT NULL
         THEN ROUND(b.avg_revenue_yoy_pct - b.usa_cpi_inflation_pct, 2)
    END AS real_growth_over_cpi_pp
FROM vw_sector_macro_benchmark b
WHERE b.fiscal_year BETWEEN 2020 AND 2025
ORDER BY b.fiscal_year ASC, b.sector ASC;

-- @name: q7_quarterly_momentum_and_seasonality
-- @desc: 单季财报窗口分析：计算各企业季度季节性指数及最新单季同比 (YoY) 增长动能
WITH q_yoy AS (
    SELECT
        q.ticker,
        c.company_name_cn,
        c.sector,
        q.period_end_date,
        q.calendar_year,
        q.calendar_quarter,
        ROUND(q.revenue_musd, 1) AS revenue_musd,
        ROUND(q.net_income_musd, 1) AS net_income_musd,
        LAG(q.revenue_musd, 4) OVER (
            PARTITION BY q.ticker
            ORDER BY q.calendar_year, q.calendar_quarter
        ) AS same_q_last_year_rev
    FROM fact_financial_quarterly q
    JOIN dim_company c ON q.ticker = c.ticker
    WHERE q.calendar_year >= 2022
),
seasonal AS (
    SELECT
        ticker,
        calendar_quarter,
        AVG(revenue_musd) AS avg_q_rev
    FROM q_yoy
    WHERE calendar_year BETWEEN 2022 AND 2025
    GROUP BY ticker, calendar_quarter
),
seasonal_idx AS (
    SELECT
        ticker,
        calendar_quarter,
        ROUND(avg_q_rev * 100.0 / AVG(avg_q_rev) OVER (PARTITION BY ticker), 1) AS seasonality_index
    FROM seasonal
),
latest_q AS (
    SELECT
        *,
        ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY period_end_date DESC) AS rn
    FROM q_yoy
)
SELECT
    l.ticker,
    l.company_name_cn,
    l.sector,
    l.period_end_date AS latest_quarter_end,
    l.calendar_year,
    l.calendar_quarter,
    l.revenue_musd AS latest_q_revenue_musd,
    l.net_income_musd AS latest_q_net_income_musd,
    CASE WHEN l.same_q_last_year_rev > 0
         THEN ROUND((l.revenue_musd - l.same_q_last_year_rev) * 100.0 / l.same_q_last_year_rev, 2)
    END AS latest_q_rev_yoy_pct,
    s1.seasonality_index AS q1_idx,
    s2.seasonality_index AS q2_idx,
    s3.seasonality_index AS q3_idx,
    s4.seasonality_index AS q4_idx
FROM latest_q l
LEFT JOIN seasonal_idx s1 ON l.ticker = s1.ticker AND s1.calendar_quarter = 1
LEFT JOIN seasonal_idx s2 ON l.ticker = s2.ticker AND s2.calendar_quarter = 2
LEFT JOIN seasonal_idx s3 ON l.ticker = s3.ticker AND s3.calendar_quarter = 3
LEFT JOIN seasonal_idx s4 ON l.ticker = s4.ticker AND s4.calendar_quarter = 4
WHERE l.rn = 1
ORDER BY latest_q_rev_yoy_pct DESC;

-- @name: q8_sector_divergence_summary
-- @desc: 科技/AI平台 vs 全球零售消费双板块利润池结构剪刀差 (2019 vs 2025)
WITH sec_agg AS (
    SELECT
        fiscal_year,
        sector,
        ROUND(SUM(revenue_musd), 1) AS total_rev_musd,
        ROUND(SUM(net_income_musd), 1) AS total_ni_musd,
        ROUND(SUM(free_cash_flow_musd), 1) AS total_fcf_musd,
        ROUND(SUM(capex_musd), 1) AS total_capex_musd,
        ROUND(SUM(net_income_musd) * 100.0 / NULLIF(SUM(revenue_musd), 0), 2) AS weighted_net_margin_pct
    FROM vw_company_financial_metrics
    WHERE fiscal_year IN (2019, 2022, 2025)
    GROUP BY fiscal_year, sector
)
SELECT
    fiscal_year,
    sector,
    total_rev_musd,
    ROUND(total_rev_musd * 100.0 / SUM(total_rev_musd) OVER (PARTITION BY fiscal_year), 2) AS rev_pool_share_pct,
    total_ni_musd,
    ROUND(total_ni_musd * 100.0 / SUM(total_ni_musd) OVER (PARTITION BY fiscal_year), 2) AS ni_pool_share_pct,
    total_fcf_musd,
    total_capex_musd,
    weighted_net_margin_pct
FROM sec_agg
ORDER BY fiscal_year ASC, sector ASC;
