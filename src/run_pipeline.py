"""端到端商业数据分析应用统一入口（CLI）。

支持能力：
1. 默认一键运行本地全链路：SQL 8套商业查询 -> Python 建模与制图 -> DeepSeek 商业报告 (MD + 自包含 HTML)
2. `--refresh-api`：重新联网拉取最新 SEC EDGAR & World Bank 公开商业数据并重建数仓
3. `--ask "问题"`：通过 DeepSeek Function Calling 进行自然语言交互式查库问答
4. 自动将 4 张高清 PNG 图表以 Base64 内嵌至 HTML，单文件即可浏览器离线打开或打印为 PDF
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
from pathlib import Path
from typing import List

from src.config import CHARTS_DIR, DB_PATH, OUTPUT_DIR
from src.deepseek_agent import generate_commercial_report, run_deepseek_agent
from src.etl_public_data import run_etl
from src.python_modeling import run_modeling
from src.sql_analytics import run_all_commercial_queries


def _inline_md(text: str) -> str:
    """将行内 Markdown（加粗、行内代码、数学符号美化）转为安全 HTML。"""
    s = html.escape(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\$([^$]+)\$", lambda m: f"<span class='math'>{m.group(1)}</span>", s)
    return s


def _embed_image_html(alt: str, rel_path: str) -> str:
    img_path = OUTPUT_DIR / rel_path
    if not img_path.exists():
        img_path = CHARTS_DIR / Path(rel_path).name
    if not img_path.exists():
        return f"<p class='img-missing'>[图表缺失: {html.escape(rel_path)}]</p>"
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return (
        "<figure class='chart-card'>"
        f"<img src='data:image/png;base64,{b64}' alt='{html.escape(alt)}' />"
        f"<figcaption>{html.escape(alt)}</figcaption>"
        "</figure>"
    )


def markdown_to_html_body(md_text: str) -> str:
    """轻量零依赖 Markdown -> 商业报告 HTML 渲染器（支持标题、表格、引用、列表、内嵌图表）。"""
    lines = md_text.splitlines()
    out: List[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        if line == "---":
            out.append("<hr />")
            i += 1
            continue

        # 图片 ![alt](path)
        img_m = re.match(r"^!\[(.*?)\]\((.*?)\)$", line)
        if img_m:
            out.append(_embed_image_html(img_m.group(1), img_m.group(2)))
            i += 1
            continue

        # 标题
        h_m = re.match(r"^(#{1,4})\s+(.+)$", line)
        if h_m:
            lvl = len(h_m.group(1))
            out.append(f"<h{lvl}>{_inline_md(h_m.group(2))}</h{lvl}>")
            i += 1
            continue

        # 引用块
        if line.startswith("> "):
            q_lines = []
            while i < n and lines[i].strip().startswith("> "):
                q_lines.append(_inline_md(lines[i].strip()[2:]))
                i += 1
            out.append("<blockquote>" + "<br />".join(q_lines) + "</blockquote>")
            continue

        # Markdown 表格
        if line.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            headers = [c.strip() for c in line.strip("|").split("|")]
            i += 2
            rows_html = []
            while i < n and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                tds = "".join(f"<td>{_inline_md(c)}</td>" for c in cells)
                rows_html.append(f"<tr>{tds}</tr>")
                i += 1
            ths = "".join(f"<th>{_inline_md(h)}</th>" for h in headers)
            out.append(
                "<div class='table-wrap'><table>"
                f"<thead><tr>{ths}</tr></thead>"
                f"<tbody>{''.join(rows_html)}</tbody>"
                "</table></div>"
            )
            continue

        # 无序 / 有序列表
        if re.match(r"^[-*]\s+", line):
            items = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*]\s+", "", lines[i].strip())
                items.append(f"<li>{_inline_md(item_txt)}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue

        if re.match(r"^\d+\.\s+", line):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_txt = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items.append(f"<li>{_inline_md(item_txt)}</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
            continue

        # 普通段落
        out.append(f"<p>{_inline_md(line)}</p>")
        i += 1

    return "\n".join(out)


def render_standalone_html(md_path: Path, html_path: Path) -> Path:
    md_text = md_path.read_text(encoding="utf-8")
    body_html = markdown_to_html_body(md_text)
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>全球标杆商业巨头财务与AI周期深度分析报告 (2019-2026)</title>
<style>
  :root {{
    --bg: #f4f6fb; --card: #ffffff; --text: #1e293b; --muted: #64748b;
    --primary: #1d4ed8; --accent: #0f766e; --border: #e2e8f0;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 32px 18px; background: var(--bg); color: var(--text);
    font-family: "Microsoft YaHei", "Noto Sans SC", -apple-system, BlinkMacSystemFont, sans-serif;
    line-height: 1.75;
  }}
  .container {{
    max-width: 1120px; margin: 0 auto; background: var(--card);
    border-radius: 14px; padding: 44px 52px;
    box-shadow: 0 10px 35px rgba(15, 23, 42, 0.08);
  }}
  h1 {{
    font-size: 1.85rem; color: #0f172a; border-bottom: 3px solid var(--primary);
    padding-bottom: 14px; margin-top: 0;
  }}
  h2 {{
    font-size: 1.32rem; color: var(--primary); margin-top: 34px;
    border-left: 4px solid var(--primary); padding-left: 12px;
  }}
  h3 {{ font-size: 1.08rem; color: #0f172a; margin-top: 22px; }}
  blockquote {{
    margin: 16px 0; padding: 14px 18px; background: #eff6ff;
    border-left: 4px solid var(--primary); border-radius: 6px;
    color: #1e3a8a; font-size: 0.94rem;
  }}
  code {{
    background: #f1f5f9; color: #be123c; padding: 2px 6px; border-radius: 4px;
    font-family: Consolas, monospace; font-size: 0.9em;
  }}
  .math {{ font-family: "Cambria Math", Georgia, serif; font-style: italic; color: #0f172a; }}
  .table-wrap {{ overflow-x: auto; margin: 18px 0; }}
  table {{
    width: 100%; border-collapse: collapse; font-size: 0.9rem;
    background: #fff; border: 1px solid var(--border);
  }}
  th {{
    background: #0f172a; color: #fff; font-weight: 600;
    padding: 10px 10px; text-align: center; white-space: nowrap;
  }}
  td {{
    padding: 9px 10px; border-bottom: 1px solid var(--border);
    text-align: center; white-space: nowrap;
  }}
  td:nth-child(2), th:nth-child(2) {{ text-align: left; }}
  tbody tr:nth-child(even) {{ background: #f8fafc; }}
  tbody tr:hover {{ background: #eff6ff; }}
  .chart-card {{
    margin: 22px 0; padding: 16px; background: #ffffff;
    border: 1px solid var(--border); border-radius: 10px; text-align: center;
  }}
  .chart-card img {{ max-width: 100%; height: auto; border-radius: 6px; }}
  .chart-card figcaption {{ margin-top: 8px; font-size: 0.88rem; color: var(--muted); }}
  ul, ol {{ padding-left: 22px; }}
  li {{ margin: 7px 0; }}
  hr {{ border: none; border-top: 1px solid var(--border); margin: 28px 0; }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .container {{ box-shadow: none; padding: 16px; }}
  }}
</style>
</head>
<body>
  <main class="container">
    {body_html}
  </main>
</body>
</html>
"""
    html_path.write_text(doc, encoding="utf-8")
    return html_path


def main() -> None:
    parser = argparse.ArgumentParser(description="DeepSeek + SQL + Python 公开商业数据分析管线")
    parser.add_argument("--refresh-api", action="store_true", help="重新联网拉取 SEC EDGAR 与 World Bank 公开数据")
    parser.add_argument("--offline", action="store_true", help="强制使用本地工具回放模式（不消耗 DeepSeek API）")
    parser.add_argument("--ask", type=str, default="", help="通过 DeepSeek Function Calling 进行交互式商业查库问答")
    args = parser.parse_args()

    # 仅在数据库不存在或显式要求刷新时才执行 ETL
    if args.refresh_api or not DB_PATH.exists():
        run_etl(force_refresh=args.refresh_api)
    else:
        print(f"[Pipeline] 复用本地缓存数仓: {DB_PATH}（零联网）")

    # 交互式问答模式
    if args.ask.strip():
        answer, trace = run_deepseek_agent(args.ask.strip())
        print("\n=== DeepSeek 商业分析回答 ===\n")
        print(answer)
        print(f"\n[工具调用次数: {len(trace)}]")
        return

    sql_res = run_all_commercial_queries(export=True)
    mod_res = run_modeling()
    rep_res = generate_commercial_report(force_offline=args.offline)

    md_path = Path(rep_res["report_path"])
    html_path = render_standalone_html(md_path, OUTPUT_DIR / "commercial_report.html")

    summary = {
        "sql_queries_executed": len(sql_res),
        "charts_generated": len(mod_res["charts"]),
        "report_mode": rep_res["mode"],
        "markdown_report": str(md_path),
        "html_report": str(html_path),
        "html_size_kb": round(html_path.stat().st_size / 1024.0, 1),
    }
    print("[Pipeline] 端到端执行完成:", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
