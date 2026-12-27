"""公开商业数据实时 ETL 管道。

从美国证监会 SEC EDGAR 官方 XBRL API 与世界银行 World Bank Open Data API
实时拉取 8 家全球商业巨头的 10-K/10-Q 官方审计财报与宏观经济数据，
经多标签口径对齐、财年日历化对齐、第四季度反推与财务勾稽校验后，
写入标准化 SQLite 商业数据仓库。
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config import (
    COMPANIES,
    DATA_DIR,
    DB_PATH,
    END_YEAR,
    FLOW_METRICS,
    INSTANT_METRICS,
    RAW_DATA_DIR,
    SEC_COMPANY_FACTS_URL,
    SEC_USER_AGENT,
    SQL_DIR,
    START_YEAR,
    WORLD_BANK_COUNTRIES,
    WORLD_BANK_INDICATORS,
    WORLD_BANK_URL,
    XBRL_TAG_MAP,
)

# 针对个别企业的特殊 XBRL 科目优先顺序（如沃尔玛总营收含会员费在 Revenues 中）
COMPANY_TAG_OVERRIDES: Dict[str, Dict[str, List[str]]] = {
    "WMT": {
        "revenue": [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
        ],
        "cost_of_revenue": [
            "CostOfGoodsAndServicesSold",
            "CostOfRevenue",
        ],
    },
    "AMZN": {
        "rd_expense": [
            "TechnologyAndContentExpense",
            "ResearchAndDevelopmentExpense",
        ],
        "capex": [
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ],
    },
    "COST": {
        "cost_of_revenue": [
            "CostOfGoodsAndServicesSold",
            "CostOfRevenue",
        ],
    },
}


def build_http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=4,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": SEC_USER_AGENT})
    return session


def fetch_sec_company_facts(
    session: requests.Session, ticker: str, cik: str, force_refresh: bool = False
) -> Dict[str, Any]:
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = RAW_DATA_DIR / f"sec_{ticker}_CIK{cik}.json"
    if cache_file.exists() and not force_refresh:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    url = SEC_COMPANY_FACTS_URL.format(cik=cik)
    resp = session.get(url, timeout=35)
    resp.raise_for_status()
    payload = resp.json()
    cache_file.write_text(json.dumps(payload), encoding="utf-8")
    time.sleep(0.2)  # 遵守 SEC EDGAR 公开接口速率限制 (<10 req/s)
    return payload


def fetch_world_bank_indicator(
    session: requests.Session,
    metric_name: str,
    indicator_code: str,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = RAW_DATA_DIR / f"wb_{metric_name}_{indicator_code}.json"
    if cache_file.exists() and not force_refresh:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    countries = ";".join(WORLD_BANK_COUNTRIES.keys())
    url = WORLD_BANK_URL.format(countries=countries, indicator=indicator_code)
    resp = session.get(url, timeout=35)
    resp.raise_for_status()
    data = resp.json()
    rows = data[1] if isinstance(data, list) and len(data) > 1 and data[1] else []
    cache_file.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def calendarize_operating_year(end_date_str: str) -> int:
    """将财年截止日标准化为可比商业经营年度。

    规则：若财年截止日在 1 月或 2 月（如英伟达、沃尔玛 1 月底结账），
    其 11 个月经营均发生在前一日历年，故归入 `end_year - 1`，确保跨企业宏观对齐。
    """
    dt = datetime.strptime(end_date_str, "%Y-%m-%d")
    return dt.year - 1 if dt.month <= 2 else dt.year


def get_tag_list(ticker: str, metric: str) -> List[str]:
    if ticker in COMPANY_TAG_OVERRIDES and metric in COMPANY_TAG_OVERRIDES[ticker]:
        return COMPANY_TAG_OVERRIDES[ticker][metric]
    return XBRL_TAG_MAP[metric]


def extract_annual_metric(
    gaap: Dict[str, Any], ticker: str, metric: str
) -> Dict[int, Tuple[float, str, str]]:
    """提取单指标年度 10-K 审计数值，返回 {operating_year: (value_musd, end_date, filed_date)}。"""
    is_flow = metric in FLOW_METRICS
    tags = get_tag_list(ticker, metric)
    result: Dict[int, Tuple[float, str, str, int]] = {}  # yr -> (val, end, filed, priority)

    for priority, tag in enumerate(tags):
        if tag not in gaap:
            continue
        usd_items = gaap[tag].get("units", {}).get("USD", [])
        for item in usd_items:
            form = item.get("form", "")
            if form not in ("10-K", "10-K/A"):
                continue
            end_s = item.get("end")
            val = item.get("val")
            filed_s = item.get("filed", "")
            if not end_s or val is None:
                continue

            if is_flow:
                start_s = item.get("start")
                if not start_s:
                    continue
                days = (
                    datetime.strptime(end_s, "%Y-%m-%d")
                    - datetime.strptime(start_s, "%Y-%m-%d")
                ).days
                if not (330 <= days <= 385):
                    continue
            else:
                # 存量科目要求属于年报基准期末（排除非年报末日干扰）
                if item.get("fp") not in ("FY", None, ""):
                    continue

            op_year = calendarize_operating_year(end_s)
            if not (START_YEAR <= op_year <= END_YEAR):
                continue

            val_musd = float(val) / 1e6
            if metric == "capex":
                val_musd = abs(val_musd)

            existing = result.get(op_year)
            # 同一经营年度优先取高优先级 tag；同 tag 取最新 filed 披露（覆盖重述）
            if existing is None:
                result[op_year] = (val_musd, end_s, filed_s, priority)
            else:
                _, prev_end, prev_filed, prev_prio = existing
                if priority < prev_prio:
                    result[op_year] = (val_musd, end_s, filed_s, priority)
                elif priority == prev_prio and (filed_s, end_s) > (prev_filed, prev_end):
                    result[op_year] = (val_musd, end_s, filed_s, priority)

    return {yr: (v, e, f) for yr, (v, e, f, _) in result.items()}


def extract_quarterly_metric(
    gaap: Dict[str, Any], ticker: str, metric: str
) -> Dict[str, Tuple[float, str, str]]:
    """提取单季 75-105 天 10-Q/10-K 指标，返回 {end_date: (val_musd, start_date, filed_date)}。"""
    tags = get_tag_list(ticker, metric)
    result: Dict[str, Tuple[float, str, str, int]] = {}

    for priority, tag in enumerate(tags):
        if tag not in gaap:
            continue
        usd_items = gaap[tag].get("units", {}).get("USD", [])
        for item in usd_items:
            form = item.get("form", "")
            if form not in ("10-Q", "10-Q/A", "10-K", "10-K/A"):
                continue
            start_s = item.get("start")
            end_s = item.get("end")
            val = item.get("val")
            filed_s = item.get("filed", "")
            if not start_s or not end_s or val is None:
                continue

            days = (
                datetime.strptime(end_s, "%Y-%m-%d")
                - datetime.strptime(start_s, "%Y-%m-%d")
            ).days
            if not (75 <= days <= 105):
                continue

            if end_s < "2020-01-01":
                continue

            val_musd = float(val) / 1e6
            existing = result.get(end_s)
            if existing is None:
                result[end_s] = (val_musd, start_s, filed_s, priority)
            else:
                _, _, prev_filed, prev_prio = existing
                if priority < prev_prio or (priority == prev_prio and filed_s > prev_filed):
                    result[end_s] = (val_musd, start_s, filed_s, priority)

    return {end_s: (v, st, fl) for end_s, (v, st, fl, _) in result.items()}


def parse_company_records(
    company: Dict[str, Any], payload: Dict[str, Any]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    ticker = company["ticker"]
    gaap = payload.get("facts", {}).get("us-gaap", {})

    # 1. 提取年度指标
    annual_by_metric: Dict[str, Dict[int, Tuple[float, str, str]]] = {}
    for metric in XBRL_TAG_MAP:
        annual_by_metric[metric] = extract_annual_metric(gaap, ticker, metric)

    all_years = sorted(annual_by_metric["revenue"].keys())
    annual_rows: List[Dict[str, Any]] = []
    annual_lookup: Dict[int, Dict[str, Any]] = {}

    for yr in all_years:
        rev_tuple = annual_by_metric["revenue"].get(yr)
        if not rev_tuple:
            continue
        rev, end_date, filed_date = rev_tuple

        def val(m: str) -> Optional[float]:
            t = annual_by_metric[m].get(yr)
            return t[0] if t else None

        cost = val("cost_of_revenue")
        gp = val("gross_profit")
        # 财务勾稽补齐：毛利 = 营收 - 营业成本
        if gp is None and rev is not None and cost is not None:
            gp = rev - cost
        elif cost is None and rev is not None and gp is not None:
            cost = rev - gp

        ocf = val("operating_cash_flow")
        capex = val("capex")
        fcf = (ocf - capex) if (ocf is not None and capex is not None) else None

        assets = val("total_assets")
        equity = val("stockholders_equity")
        liab = val("total_liabilities")
        if liab is None and assets is not None and equity is not None:
            liab = assets - equity

        row = {
            "ticker": ticker,
            "fiscal_year": yr,
            "period_end_date": end_date,
            "filed_date": filed_date,
            "revenue_musd": round(rev, 2) if rev is not None else None,
            "cost_of_revenue_musd": round(cost, 2) if cost is not None else None,
            "gross_profit_musd": round(gp, 2) if gp is not None else None,
            "rd_expense_musd": round(val("rd_expense"), 2) if val("rd_expense") is not None else None,
            "operating_income_musd": round(val("operating_income"), 2) if val("operating_income") is not None else None,
            "net_income_musd": round(val("net_income"), 2) if val("net_income") is not None else None,
            "operating_cash_flow_musd": round(ocf, 2) if ocf is not None else None,
            "capex_musd": round(capex, 2) if capex is not None else None,
            "free_cash_flow_musd": round(fcf, 2) if fcf is not None else None,
            "total_assets_musd": round(assets, 2) if assets is not None else None,
            "total_liabilities_musd": round(liab, 2) if liab is not None else None,
            "stockholders_equity_musd": round(equity, 2) if equity is not None else None,
            "cash_and_equivalents_musd": round(val("cash_and_equivalents"), 2)
            if val("cash_and_equivalents") is not None
            else None,
        }
        annual_rows.append(row)
        annual_lookup[yr] = row

    # 2. 提取单季指标 + 反推缺失的年报第四季度（SEC 10-K 常只披露全年合计数）
    q_rev = extract_quarterly_metric(gaap, ticker, "revenue")
    q_op = extract_quarterly_metric(gaap, ticker, "operating_income")
    q_ni = extract_quarterly_metric(gaap, ticker, "net_income")

    q_by_end: Dict[str, Dict[str, Any]] = {}
    for end_s, (rev_v, _, filed_s) in sorted(q_rev.items()):
        dt = datetime.strptime(end_s, "%Y-%m-%d")
        cal_q = (dt.month - 1) // 3 + 1
        q_by_end[end_s] = {
            "ticker": ticker,
            "period_end_date": end_s,
            "calendar_year": dt.year,
            "calendar_quarter": cal_q,
            "revenue_musd": round(rev_v, 2),
            "operating_income_musd": round(q_op[end_s][0], 2) if end_s in q_op else None,
            "net_income_musd": round(q_ni[end_s][0], 2) if end_s in q_ni else None,
            "filed_date": filed_s,
        }

    # 检查每个已披露财年期末是否缺失 Q4 单季，若该财年恰有前3个单季则精准反推 Q4
    for yr, ann in annual_lookup.items():
        ann_end = ann["period_end_date"]
        if ann_end in q_by_end:
            continue
        ann_dt = datetime.strptime(ann_end, "%Y-%m-%d")
        # 找到属于同一财年（ann_dt 前 350 天内、早于 ann_dt 至少 45 天）的已披露单季
        prior_qs = [
            q
            for end_s, q in q_by_end.items()
            if 45 <= (ann_dt - datetime.strptime(end_s, "%Y-%m-%d")).days <= 340
        ]
        if len(prior_qs) == 3 and ann["revenue_musd"] is not None:
            q4_rev = ann["revenue_musd"] - sum(q["revenue_musd"] for q in prior_qs)
            if q4_rev > 0:
                q4_op = None
                if ann["operating_income_musd"] is not None and all(
                    q["operating_income_musd"] is not None for q in prior_qs
                ):
                    q4_op = round(
                        ann["operating_income_musd"]
                        - sum(q["operating_income_musd"] for q in prior_qs),
                        2,
                    )
                q4_ni = None
                if ann["net_income_musd"] is not None and all(
                    q["net_income_musd"] is not None for q in prior_qs
                ):
                    q4_ni = round(
                        ann["net_income_musd"]
                        - sum(q["net_income_musd"] for q in prior_qs),
                        2,
                    )
                cal_q = (ann_dt.month - 1) // 3 + 1
                q_by_end[ann_end] = {
                    "ticker": ticker,
                    "period_end_date": ann_end,
                    "calendar_year": ann_dt.year,
                    "calendar_quarter": cal_q,
                    "revenue_musd": round(q4_rev, 2),
                    "operating_income_musd": q4_op,
                    "net_income_musd": q4_ni,
                    "filed_date": ann["filed_date"],
                }

    quarterly_rows = sorted(q_by_end.values(), key=lambda x: x["period_end_date"])
    return annual_rows, quarterly_rows


def init_database(conn: sqlite3.Connection) -> None:
    schema_sql = (SQL_DIR / "01_schema.sql").read_text(encoding="utf-8")
    views_sql = (SQL_DIR / "02_views.sql").read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    conn.executescript(views_sql)
    conn.commit()


def run_etl(force_refresh: bool = False) -> Dict[str, Any]:
    """执行端到端公开商业数据 ETL，返回审计摘要。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = build_http_session()

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys = ON;")
    init_database(conn)

    # 1. 写入企业维表
    conn.executemany(
        """
        INSERT INTO dim_company (
            ticker, cik, company_name, company_name_cn, sector, business_model, fiscal_year_end_month
        ) VALUES (
            :ticker, :cik, :company_name, :company_name_cn, :sector, :business_model, :fiscal_year_end_month
        )
        ON CONFLICT(ticker) DO UPDATE SET
            company_name = excluded.company_name,
            company_name_cn = excluded.company_name_cn,
            sector = excluded.sector,
            business_model = excluded.business_model,
            fiscal_year_end_month = excluded.fiscal_year_end_month
        """,
        COMPANIES,
    )

    # 2. 拉取并写入 SEC EDGAR 财报事实表
    total_annual = 0
    total_quarterly = 0
    non_null_cells = 0
    total_cells = 0
    check_cols = [
        "revenue_musd",
        "gross_profit_musd",
        "operating_income_musd",
        "net_income_musd",
        "operating_cash_flow_musd",
        "capex_musd",
        "free_cash_flow_musd",
        "total_assets_musd",
        "total_liabilities_musd",
        "stockholders_equity_musd",
        "cash_and_equivalents_musd",
    ]

    for comp in COMPANIES:
        ticker = comp["ticker"]
        print(f"[ETL] 拉取 SEC EDGAR 官方 XBRL 财报: {ticker} ({comp['company_name_cn']})...")
        payload = fetch_sec_company_facts(session, ticker, comp["cik"], force_refresh=force_refresh)
        annual_rows, quarterly_rows = parse_company_records(comp, payload)

        for r in annual_rows:
            for c in check_cols:
                total_cells += 1
                if r.get(c) is not None:
                    non_null_cells += 1

        conn.executemany(
            """
            INSERT INTO fact_financial_annual (
                ticker, fiscal_year, period_end_date, filed_date,
                revenue_musd, cost_of_revenue_musd, gross_profit_musd, rd_expense_musd,
                operating_income_musd, net_income_musd, operating_cash_flow_musd, capex_musd,
                free_cash_flow_musd, total_assets_musd, total_liabilities_musd,
                stockholders_equity_musd, cash_and_equivalents_musd
            ) VALUES (
                :ticker, :fiscal_year, :period_end_date, :filed_date,
                :revenue_musd, :cost_of_revenue_musd, :gross_profit_musd, :rd_expense_musd,
                :operating_income_musd, :net_income_musd, :operating_cash_flow_musd, :capex_musd,
                :free_cash_flow_musd, :total_assets_musd, :total_liabilities_musd,
                :stockholders_equity_musd, :cash_and_equivalents_musd
            )
            ON CONFLICT(ticker, fiscal_year) DO UPDATE SET
                period_end_date = excluded.period_end_date,
                filed_date = excluded.filed_date,
                revenue_musd = excluded.revenue_musd,
                cost_of_revenue_musd = excluded.cost_of_revenue_musd,
                gross_profit_musd = excluded.gross_profit_musd,
                rd_expense_musd = excluded.rd_expense_musd,
                operating_income_musd = excluded.operating_income_musd,
                net_income_musd = excluded.net_income_musd,
                operating_cash_flow_musd = excluded.operating_cash_flow_musd,
                capex_musd = excluded.capex_musd,
                free_cash_flow_musd = excluded.free_cash_flow_musd,
                total_assets_musd = excluded.total_assets_musd,
                total_liabilities_musd = excluded.total_liabilities_musd,
                stockholders_equity_musd = excluded.stockholders_equity_musd,
                cash_and_equivalents_musd = excluded.cash_and_equivalents_musd
            """,
            annual_rows,
        )

        conn.executemany(
            """
            INSERT INTO fact_financial_quarterly (
                ticker, period_end_date, calendar_year, calendar_quarter,
                revenue_musd, operating_income_musd, net_income_musd, filed_date
            ) VALUES (
                :ticker, :period_end_date, :calendar_year, :calendar_quarter,
                :revenue_musd, :operating_income_musd, :net_income_musd, :filed_date
            )
            ON CONFLICT(ticker, period_end_date) DO UPDATE SET
                calendar_year = excluded.calendar_year,
                calendar_quarter = excluded.calendar_quarter,
                revenue_musd = excluded.revenue_musd,
                operating_income_musd = excluded.operating_income_musd,
                net_income_musd = excluded.net_income_musd,
                filed_date = excluded.filed_date
            """,
            quarterly_rows,
        )
        total_annual += len(annual_rows)
        total_quarterly += len(quarterly_rows)

    # 3. 拉取并写入 World Bank 宏观数据
    print("[ETL] 拉取 World Bank 公开宏观商业指标 (USA / WLD / CHN)...")
    macro_grid: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for metric_col, ind_code in WORLD_BANK_INDICATORS.items():
        try:
            rows = fetch_world_bank_indicator(session, metric_col, ind_code, force_refresh=force_refresh)
        except Exception as exc:
            print(f"[WARN] World Bank 指标 {ind_code} 拉取超时或异常，跳过该项: {exc}")
            rows = []
        for item in rows:
            cc = item.get("countryiso3code")
            yr_str = item.get("date")
            val = item.get("value")
            if cc not in WORLD_BANK_COUNTRIES or not yr_str or val is None:
                continue
            yr = int(yr_str)
            key = (cc, yr)
            if key not in macro_grid:
                macro_grid[key] = {
                    "country_code": cc,
                    "country_name": WORLD_BANK_COUNTRIES[cc],
                    "year": yr,
                    "gdp_growth_pct": None,
                    "cpi_inflation_pct": None,
                    "household_consumption_growth_pct": None,
                    "gdp_current_tusd": None,
                }
            if metric_col == "gdp_current_tusd":
                macro_grid[key][metric_col] = round(float(val) / 1e12, 3)
            else:
                macro_grid[key][metric_col] = round(float(val), 2)

    macro_rows = list(macro_grid.values())
    if macro_rows:
        conn.executemany(
            """
            INSERT INTO fact_macro_worldbank (
                country_code, country_name, year,
                gdp_growth_pct, cpi_inflation_pct, household_consumption_growth_pct, gdp_current_tusd
            ) VALUES (
                :country_code, :country_name, :year,
                :gdp_growth_pct, :cpi_inflation_pct, :household_consumption_growth_pct, :gdp_current_tusd
            )
            ON CONFLICT(country_code, year) DO UPDATE SET
                gdp_growth_pct = excluded.gdp_growth_pct,
                cpi_inflation_pct = excluded.cpi_inflation_pct,
                household_consumption_growth_pct = excluded.household_consumption_growth_pct,
                gdp_current_tusd = excluded.gdp_current_tusd
            """,
            macro_rows,
        )

    completeness = round(non_null_cells * 100.0 / max(total_cells, 1), 2)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        """
        INSERT INTO etl_audit_log (run_timestamp, source_name, records_loaded, completeness_pct, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            now_iso,
            "SEC_EDGAR + WORLD_BANK",
            total_annual + total_quarterly + len(macro_rows),
            completeness,
            f"annual={total_annual}, quarterly={total_quarterly}, macro={len(macro_rows)}",
        ),
    )
    conn.commit()
    conn.close()

    summary = {
        "db_path": str(DB_PATH),
        "companies": len(COMPANIES),
        "annual_records": total_annual,
        "quarterly_records": total_quarterly,
        "macro_records": len(macro_rows),
        "core_field_completeness_pct": completeness,
        "timestamp_utc": now_iso,
    }
    print("[ETL] 完成:", json.dumps(summary, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    run_etl(force_refresh=False)
