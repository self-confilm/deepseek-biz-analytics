"""Python 商业统计建模与出版级中文可视化图表生成模块（纯本地离线运行）。

功能覆盖：
1. 增长质量综合评分（MinMax 标准化 + ROE 缩尾处理 + 5 维加权）
2. K-Means 商业模式无监督聚类 + 轮廓系数评估
3. Spearman 商业规律统计相关性与显著性检验（2019-2025 面板数据）
4. 对数线性趋势 CAGR 建模 + 2026 已披露年报样本外回测验证
5. 4 张高清中文商业分析图表（300 DPI PNG）
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import MinMaxScaler, StandardScaler

from src.config import CHARTS_DIR, DB_PATH, OUTPUT_DIR, UNIFIED_BENCHMARK_YEAR


def setup_matplotlib_cn() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "Noto Sans SC", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["axes.facecolor"] = "#FAFAFC"
    plt.rcParams["axes.edgecolor"] = "#D0D7DE"
    plt.rcParams["grid.color"] = "#E5E9F0"
    plt.rcParams["grid.linestyle"] = "--"
    plt.rcParams["grid.alpha"] = 0.8


def load_warehouse_frames() -> Dict[str, pd.DataFrame]:
    uri = f"file:{DB_PATH.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        metrics = pd.read_sql_query(
            "SELECT * FROM vw_company_financial_metrics ORDER BY ticker, fiscal_year", conn
        )
        sector_macro = pd.read_sql_query(
            "SELECT * FROM vw_sector_macro_benchmark ORDER BY fiscal_year, sector", conn
        )
        quarterly = pd.read_sql_query(
            "SELECT * FROM fact_financial_quarterly ORDER BY ticker, period_end_date", conn
        )
    finally:
        conn.close()
    return {"metrics": metrics, "sector_macro": sector_macro, "quarterly": quarterly}


def compute_growth_quality_and_clusters(metrics: pd.DataFrame) -> tuple:
    df_19_25 = metrics[metrics["fiscal_year"].between(2019, UNIFIED_BENCHMARK_YEAR)].copy()
    df_23_25 = metrics[metrics["fiscal_year"].between(2023, UNIFIED_BENCHMARK_YEAR)].copy()
    df_25 = metrics[metrics["fiscal_year"] == UNIFIED_BENCHMARK_YEAR].copy()

    # 3年平均增速与营收增速波动率
    agg_3y = (
        df_23_25.groupby("ticker")
        .agg(
            avg_3y_rev_yoy=("revenue_yoy_pct", "mean"),
            rev_yoy_std=("revenue_yoy_pct", "std"),
            avg_3y_fcf_margin=("fcf_margin_pct", "mean"),
        )
        .reset_index()
    )
    board = df_25.merge(agg_3y, on="ticker", how="left")

    # 稳定性得分：1 / (1 + std/20)，波动越小越稳健
    board["stability_raw"] = 1.0 / (1.0 + board["rev_yoy_std"].fillna(15.0) / 20.0)
    # 缩尾处理：防止苹果极端回购杠杆 ROE(171%) 与英伟达超常增速(102%)过度挤压其余企业区分度
    board["roe_capped"] = board["roe_pct"].clip(lower=0, upper=100)
    board["yoy_capped"] = board["avg_3y_rev_yoy"].clip(lower=-10, upper=60)

    score_cols = {
        "yoy_capped": ("score_growth", 0.25),
        "net_margin_pct": ("score_profit", 0.20),
        "avg_3y_fcf_margin": ("score_fcf", 0.20),
        "roe_capped": ("score_roe", 0.20),
        "stability_raw": ("score_stability", 0.15),
    }
    scaler = MinMaxScaler(feature_range=(20, 100))
    scaled_mat = scaler.fit_transform(board[list(score_cols.keys())])
    board["composite_score"] = 0.0
    for idx, (_, (col_out, weight)) in enumerate(score_cols.items()):
        board[col_out] = np.round(scaled_mat[:, idx], 1)
        board["composite_score"] += scaled_mat[:, idx] * weight
    board["composite_score"] = np.round(board["composite_score"], 1)

    # K-Means 无监督商业模式聚类 (k=3)
    cluster_feats = ["net_margin_pct", "asset_turnover", "capex_intensity_pct", "yoy_capped"]
    X_std = StandardScaler().fit_transform(board[cluster_feats].fillna(0))
    km = KMeans(n_clusters=3, random_state=42, n_init=20)
    board["cluster_id"] = km.fit_predict(X_std)
    sil_score = round(float(silhouette_score(X_std, board["cluster_id"])), 3)

    # 按簇特征自动赋予可读商业标签
    cluster_labels: Dict[int, str] = {}
    for cid, grp in board.groupby("cluster_id"):
        if grp["asset_turnover"].mean() >= 2.0:
            cluster_labels[cid] = "高周转规模零售型"
        elif grp["net_margin_pct"].mean() >= 45.0:
            cluster_labels[cid] = "AI算力超高利润爆发型"
        else:
            cluster_labels[cid] = "科技平台高毛利重投入型"
    board["cluster_label"] = board["cluster_id"].map(cluster_labels)

    board = board.sort_values("composite_score", ascending=False).reset_index(drop=True)
    return board, sil_score, df_19_25


def compute_correlations_and_forecasts(metrics: pd.DataFrame) -> Dict[str, Any]:
    panel = metrics[metrics["fiscal_year"].between(2019, UNIFIED_BENCHMARK_YEAR)].copy()

    def spearman_pair(col_x: str, col_y: str, label: str) -> Dict[str, Any]:
        sub = panel[[col_x, col_y]].dropna()
        rho, pval = stats.spearmanr(sub[col_x], sub[col_y])
        return {
            "pair": label,
            "x": col_x,
            "y": col_y,
            "n_samples": int(len(sub)),
            "spearman_rho": round(float(rho), 3),
            "p_value": round(float(pval), 6),
            "significant_005": bool(pval < 0.05),
        }

    corr_tests = [
        spearman_pair("gross_margin_pct", "net_margin_pct", "毛利率 vs 净利率"),
        spearman_pair("asset_turnover", "net_margin_pct", "资产周转率 vs 净利率（商业模式权衡）"),
        spearman_pair("capex_intensity_pct", "fcf_margin_pct", "CapEx强度 vs 自由现金流利润率"),
        spearman_pair("rd_intensity_pct", "gross_margin_pct", "研发强度 vs 毛利率（技术护城河）"),
    ]

    # 对数线性趋势建模 (2019-2025) + 2026 已披露年报样本外回测
    forecasts: List[Dict[str, Any]] = []
    actual_2026 = (
        metrics[metrics["fiscal_year"] == 2026].set_index("ticker")["revenue_musd"].to_dict()
    )

    for ticker, grp in panel.groupby("ticker"):
        g = grp.sort_values("fiscal_year")
        yrs = g["fiscal_year"].values.astype(float)
        revs = g["revenue_musd"].values.astype(float)
        log_revs = np.log(revs)
        reg = stats.linregress(yrs, log_revs)
        trend_cagr = (np.exp(reg.slope) - 1.0) * 100.0
        point_cagr = ((revs[-1] / revs[0]) ** (1.0 / (yrs[-1] - yrs[0])) - 1.0) * 100.0
        pred_2026 = float(np.exp(reg.intercept + reg.slope * 2026.0))
        pred_2027 = float(np.exp(reg.intercept + reg.slope * 2027.0))

        act_26 = actual_2026.get(ticker)
        backtest_err_pct = (
            round((act_26 - pred_2026) * 100.0 / act_26, 2) if act_26 is not None else None
        )
        forecasts.append(
            {
                "ticker": ticker,
                "company_name_cn": g["company_name_cn"].iloc[0],
                "cagr_2019_2025_pct": round(float(point_cagr), 2),
                "log_trend_cagr_pct": round(float(trend_cagr), 2),
                "r_squared": round(float(reg.rvalue ** 2), 3),
                "rev_2025_musd": round(float(revs[-1]), 1),
                "pred_2026_musd": round(pred_2026, 1),
                "actual_2026_musd": round(float(act_26), 1) if act_26 is not None else None,
                "backtest_diff_pct": backtest_err_pct,
                "pred_2027_musd": round(pred_2027, 1),
            }
        )

    forecasts.sort(key=lambda x: x["cagr_2019_2025_pct"], reverse=True)
    return {"spearman_tests": corr_tests, "revenue_forecasts": forecasts}


def generate_charts(
    metrics: pd.DataFrame,
    sector_macro: pd.DataFrame,
    board: pd.DataFrame,
) -> List[str]:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    setup_matplotlib_cn()
    saved: List[str] = []

    # ------------------------------------------------------------------
    # 图1: 2025 营收 vs 净利润对比 + 科技/零售利润池剪刀差
    # ------------------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6), gridspec_kw={"width_ratios": [1.35, 1]})
    df25 = metrics[metrics["fiscal_year"] == UNIFIED_BENCHMARK_YEAR].sort_values(
        "revenue_musd", ascending=True
    )
    y_pos = np.arange(len(df25))
    h = 0.36
    ax1.barh(y_pos + h / 2, df25["revenue_musd"] / 1000.0, height=h, color="#2563EB", label="营业收入 (十亿美元)")
    ax1.barh(y_pos - h / 2, df25["net_income_musd"] / 1000.0, height=h, color="#F59E0B", label="净利润 (十亿美元)")
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([f"{r.company_name_cn} ({r.ticker})" for r in df25.itertuples()], fontsize=10)
    ax1.set_xlabel("金额（十亿美元 / $B）", fontsize=10)
    ax1.set_title("2025年营收规模与净利润对比（亚马逊首超沃尔玛）", fontsize=12, fontweight="bold", pad=10)
    ax1.grid(axis="x")
    ax1.legend(loc="lower right", frameon=True)
    for i, r in enumerate(df25.itertuples()):
        ax1.text(r.revenue_musd / 1000.0 + 8, i + h / 2, f"${r.revenue_musd/1000:.0f}B", va="center", fontsize=8.5, color="#1E3A8A")
        ax1.text(r.net_income_musd / 1000.0 + 8, i - h / 2, f"${r.net_income_musd/1000:.0f}B ({r.net_margin_pct:.1f}%)", va="center", fontsize=8.5, color="#B45309")
    ax1.set_xlim(0, 860)

    # 右图：2019 vs 2025 科技板块营收占比 vs 利润池占比
    yrs_cmp = [2019, 2022, 2025]
    tech_rev_sh, tech_ni_sh, ret_rev_sh, ret_ni_sh = [], [], [], []
    for yr in yrs_cmp:
        sub = metrics[metrics["fiscal_year"] == yr]
        tot_r = sub["revenue_musd"].sum()
        tot_n = sub["net_income_musd"].sum()
        t_sub = sub[sub["sector"] == "科技与AI平台"]
        tech_rev_sh.append(t_sub["revenue_musd"].sum() * 100.0 / tot_r)
        tech_ni_sh.append(t_sub["net_income_musd"].sum() * 100.0 / tot_n)
        ret_rev_sh.append(100.0 - tech_rev_sh[-1])
        ret_ni_sh.append(100.0 - tech_ni_sh[-1])

    x = np.arange(len(yrs_cmp))
    w = 0.34
    b1 = ax2.bar(x - w / 2, tech_rev_sh, width=w, color="#3B82F6", label="科技与AI板块·营收份额")
    b2 = ax2.bar(x + w / 2, tech_ni_sh, width=w, color="#EF4444", label="科技与AI板块·净利润池份额")
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{yr}年" for yr in yrs_cmp], fontsize=10)
    ax2.set_ylim(0, 112)
    ax2.set_ylabel("占8家标杆企业合计比例（%）", fontsize=10)
    ax2.set_title("价值分配剪刀差：科技板块吞噬95.3%利润池", fontsize=12, fontweight="bold", pad=10)
    ax2.grid(axis="y")
    ax2.legend(loc="lower right", frameon=True)
    for bar in list(b1) + list(b2):
        val = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, val + 1.8, f"{val:.1f}%", ha="center", fontsize=9.5, fontweight="bold")

    fig.tight_layout(pad=2.0)
    p1 = CHARTS_DIR / "01_revenue_profit_pool.png"
    fig.savefig(p1, dpi=300)
    plt.close(fig)
    saved.append(str(p1))

    # ------------------------------------------------------------------
    # 图2: 杜邦商业模式象限图 + K-Means 聚类分群
    # ------------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(11.5, 6.8))
    palette = {
        "AI算力超高利润爆发型": "#DC2626",
        "科技平台高毛利重投入型": "#2563EB",
        "高周转规模零售型": "#059669",
    }
    # 绘制等 ROA 参考双曲线 (ROA = 净利率 * 资产周转率)
    x_curve = np.linspace(0.35, 4.1, 200)
    for roa_val, ls in [(10, ":"), (20, "--"), (40, "-.")]:
        y_curve = roa_val / x_curve
        mask = y_curve <= 64
        ax.plot(x_curve[mask], y_curve[mask], linestyle=ls, color="#94A3B8", alpha=0.65, linewidth=1.1)
        ax.text(x_curve[mask][-1] - 0.15, y_curve[mask][-1] + 0.8, f"ROA={roa_val}%", fontsize=8.5, color="#64748B")

    for label, grp in board.groupby("cluster_label"):
        ax.scatter(
            grp["asset_turnover"],
            grp["net_margin_pct"],
            s=grp["net_income_musd"] / 42.0 + 180,
            c=palette.get(label, "#6366F1"),
            alpha=0.82,
            edgecolors="white",
            linewidth=2.0,
            label=f"K-Means簇: {label}",
            zorder=4,
        )
    offsets = {
        "NVDA": (0.12, -2.5),
        "MSFT": (0.10, 2.2),
        "GOOGL": (0.12, 1.8),
        "META": (0.10, -3.2),
        "AAPL": (0.12, -1.5),
        "AMZN": (0.12, 1.5),
        "WMT": (-0.15, 4.0),
        "COST": (-0.52, 4.0),
    }
    for r in board.itertuples():
        dx, dy = offsets.get(r.ticker, (0.08, 1.5))
        ax.annotate(
            f"{r.company_name_cn} ({r.ticker})\nROE {r.roe_pct:.1f}%",
            xy=(r.asset_turnover, r.net_margin_pct),
            xytext=(r.asset_turnover + dx, r.net_margin_pct + dy),
            fontsize=9,
            fontweight="bold",
            color="#1E293B",
            arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.8),
            zorder=5,
        )

    ax.set_xlabel("资产周转率（次/年，衡量供应链与周转效率）", fontsize=11)
    ax.set_ylabel("销售净利率（%，衡量护城河与定价权）", fontsize=11)
    ax.set_title("2025年杜邦核心驱动象限与 K-Means 商业模式聚类（气泡大小=净利润）", fontsize=13, fontweight="bold", pad=12)
    ax.set_xlim(0.25, 4.2)
    ax.set_ylim(-2, 64)
    ax.grid(True)
    from matplotlib.lines import Line2D
    legend_handles = [
        Line2D([0], [0], marker="o", color="w", label=f"K-Means簇: {lbl}",
               markerfacecolor=clr, markersize=10, markeredgecolor="white")
        for lbl, clr in palette.items()
    ]
    ax.legend(handles=legend_handles, loc="upper right", frameon=True, fontsize=9.5, borderpad=0.8)
    fig.tight_layout()
    p2 = CHARTS_DIR / "02_dupont_and_clusters.png"
    fig.savefig(p2, dpi=300)
    plt.close(fig)
    saved.append(str(p2))

    # ------------------------------------------------------------------
    # 图3: 2021-2025 AI 资本开支军备竞赛与自由现金流挤压效应
    # ------------------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 5.8))
    hyperscalers = ["AMZN", "GOOGL", "META", "MSFT"]
    colors_h = {"AMZN": "#F97316", "GOOGL": "#2563EB", "META": "#8B5CF6", "MSFT": "#0EA5E9"}
    sub_cap = metrics[(metrics["ticker"].isin(hyperscalers)) & (metrics["fiscal_year"].between(2021, 2025))]
    for tk in hyperscalers:
        g = sub_cap[sub_cap["ticker"] == tk].sort_values("fiscal_year")
        ax1.plot(
            g["fiscal_year"],
            g["capex_musd"] / 1000.0,
            marker="o",
            linewidth=2.6,
            markersize=7,
            color=colors_h[tk],
            label=f"{g['company_name_cn'].iloc[0]} ({tk})",
        )
        last_y = g["capex_musd"].iloc[-1] / 1000.0
        ax1.text(2025.06, last_y, f"${last_y:.0f}B", va="center", fontsize=9.5, fontweight="bold", color=colors_h[tk])
    ax1.set_xticks([2021, 2022, 2023, 2024, 2025])
    ax1.set_xlim(2020.8, 2025.65)
    ax1.set_ylabel("年度资本开支 CapEx（十亿美元）", fontsize=10.5)
    ax1.set_title("四大云/AI巨头年度资本开支飙升轨迹 (2021-2025)", fontsize=12, fontweight="bold", pad=10)
    ax1.grid(True)
    ax1.legend(loc="upper left", frameon=True)

    df25_c = metrics[metrics["fiscal_year"] == UNIFIED_BENCHMARK_YEAR].copy()
    df25_c["capex_to_ocf_pct"] = df25_c["capex_musd"] * 100.0 / df25_c["operating_cash_flow_musd"]
    df25_c = df25_c.sort_values("capex_to_ocf_pct", ascending=False)
    x2 = np.arange(len(df25_c))
    w2 = 0.36
    ax2.bar(x2 - w2 / 2, df25_c["capex_to_ocf_pct"], width=w2, color="#EF4444", alpha=0.88, label="CapEx / 经营现金流 (%)")
    ax2.bar(x2 + w2 / 2, df25_c["fcf_margin_pct"], width=w2, color="#10B981", alpha=0.88, label="自由现金流利润率 FCF Margin (%)")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(df25_c["ticker"], fontsize=10, fontweight="bold")
    ax2.set_ylabel("百分比（%）", fontsize=10.5)
    ax2.set_title("2025年资本开支吞噬现金流与自由现金流利润率对比", fontsize=12, fontweight="bold", pad=10)
    ax2.grid(axis="y")
    ax2.legend(loc="upper right", frameon=True)
    for i, r in enumerate(df25_c.itertuples()):
        ax2.text(i - w2 / 2, r.capex_to_ocf_pct + 1.5, f"{r.capex_to_ocf_pct:.0f}%", ha="center", fontsize=8.5, color="#B91C1C")
        ax2.text(i + w2 / 2, r.fcf_margin_pct + 1.5, f"{r.fcf_margin_pct:.1f}%", ha="center", fontsize=8.5, color="#047857")
    ax2.set_ylim(0, 108)

    fig.tight_layout(pad=2.0)
    p3 = CHARTS_DIR / "03_ai_capex_vs_fcf.png"
    fig.savefig(p3, dpi=300)
    plt.close(fig)
    saved.append(str(p3))

    # ------------------------------------------------------------------
    # 图4: 商业增长质量综合评分 + 宏观周期韧性走势
    # ------------------------------------------------------------------
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 5.8), gridspec_kw={"width_ratios": [1.15, 1.15]})
    b_plot = board.sort_values("composite_score", ascending=True)
    y_b = np.arange(len(b_plot))
    comps = [
        ("score_growth", 0.25, "#2563EB", "营收增速(25%)"),
        ("score_profit", 0.20, "#F59E0B", "净利率(20%)"),
        ("score_fcf", 0.20, "#10B981", "自由现金流(20%)"),
        ("score_roe", 0.20, "#8B5CF6", "资本回报ROE(20%)"),
        ("score_stability", 0.15, "#64748B", "增长稳定性(15%)"),
    ]
    left = np.zeros(len(b_plot))
    for col, wt, color, lbl in comps:
        vals = b_plot[col].values * wt
        ax1.barh(y_b, vals, left=left, color=color, height=0.58, label=lbl)
        left += vals
    ax1.set_yticks(y_b)
    ax1.set_yticklabels([f"{r.company_name_cn} ({r.ticker})" for r in b_plot.itertuples()], fontsize=10)
    ax1.set_xlim(0, 108)
    ax1.set_xlabel("商业增长质量综合评分（满分 100）", fontsize=10)
    ax1.set_title("Python 多维模型：2025企业增长质量综合评分拆解", fontsize=12, fontweight="bold", pad=10)
    ax1.grid(axis="x")
    ax1.legend(loc="lower right", fontsize=8.5, ncol=2, frameon=True)
    for i, sc in enumerate(b_plot["composite_score"]):
        ax1.text(sc + 1.2, i, f"{sc:.1f}分", va="center", fontsize=9.5, fontweight="bold", color="#0F172A")

    # 右图：宏观周期韧性 (SEC 财报 vs World Bank USA GDP/CPI)
    sm = sector_macro[sector_macro["fiscal_year"].between(2020, 2025)].copy()
    tech_m = sm[sm["sector"] == "科技与AI平台"].sort_values("fiscal_year")
    ret_m = sm[sm["sector"] == "全球零售与消费"].sort_values("fiscal_year")
    ax2.plot(tech_m["fiscal_year"], tech_m["avg_revenue_yoy_pct"], marker="o", lw=2.5, color="#2563EB", label="科技与AI平台·平均营收增速")
    ax2.plot(ret_m["fiscal_year"], ret_m["avg_revenue_yoy_pct"], marker="s", lw=2.5, color="#059669", label="全球零售与消费·平均营收增速")
    ax2.plot(tech_m["fiscal_year"], tech_m["usa_gdp_growth_pct"], marker="^", lw=2.0, ls="--", color="#64748B", label="美国实际GDP增速 (World Bank)")
    cpi_valid = tech_m.dropna(subset=["usa_cpi_inflation_pct"])
    ax2.plot(cpi_valid["fiscal_year"], cpi_valid["usa_cpi_inflation_pct"], marker="D", lw=1.8, ls=":", color="#DC2626", label="美国CPI通胀率 (World Bank)")
    ax2.axhline(0, color="#94A3B8", lw=1.0)
    ax2.set_xticks([2020, 2021, 2022, 2023, 2024, 2025])
    ax2.set_ylabel("年度变化率（%）", fontsize=10.5)
    ax2.set_title("跨源联查：双板块营收增速 vs 美国宏观GDP与通胀周期", fontsize=12, fontweight="bold", pad=10)
    ax2.grid(True)
    ax2.legend(loc="upper left", fontsize=8.8, frameon=True)

    fig.tight_layout(pad=2.0)
    p4 = CHARTS_DIR / "04_growth_score_and_forecast.png"
    fig.savefig(p4, dpi=300)
    plt.close(fig)
    saved.append(str(p4))

    return saved


def run_modeling() -> Dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    frames = load_warehouse_frames()
    board, sil_score, _ = compute_growth_quality_and_clusters(frames["metrics"])
    stats_out = compute_correlations_and_forecasts(frames["metrics"])
    chart_paths = generate_charts(frames["metrics"], frames["sector_macro"], board)

    score_cols_out = [
        "ticker", "company_name_cn", "sector", "cluster_label",
        "composite_score", "avg_3y_rev_yoy", "net_margin_pct",
        "avg_3y_fcf_margin", "roe_pct", "asset_turnover",
        "capex_intensity_pct",
    ]
    summary = {
        "benchmark_year": UNIFIED_BENCHMARK_YEAR,
        "kmeans_silhouette_score": sil_score,
        "growth_quality_ranking": board[score_cols_out].round(2).to_dict(orient="records"),
        "spearman_correlations": stats_out["spearman_tests"],
        "revenue_cagr_and_forecasts": stats_out["revenue_forecasts"],
        "charts": chart_paths,
    }
    out_file = OUTPUT_DIR / "modeling_summary.json"
    out_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_modeling()
    print(f"[Modeling] K-Means Silhouette Score = {res['kmeans_silhouette_score']}")
    print("[Modeling] Growth Quality Top 8:")
    for row in res["growth_quality_ranking"]:
        print(f"  {row['ticker']:5s} | {row['composite_score']:5.1f}分 | 簇: {row['cluster_label']}")
    print("[Modeling] Spearman Tests:")
    for t in res["spearman_correlations"]:
        print(f"  {t['pair']}: rho={t['spearman_rho']}, p={t['p_value']}, sig={t['significant_005']}")
    print("[Modeling] Charts saved:", len(res["charts"]))
