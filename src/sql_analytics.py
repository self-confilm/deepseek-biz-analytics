"""SQL 商业分析执行引擎与安全只读护栏。

既用于批量执行 `sql/03_commercial_queries.sql` 中的 8 套商业分析模型并落盘，
也作为 DeepSeek Function Calling 的底层安全只读 SQL 执行器。
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

from src.config import DB_PATH, SQL_DIR, SQL_EXPORTS_DIR

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


def validate_readonly_sql(sql: str) -> str:
    """安全校验：仅允许单条只读 SELECT / WITH 查询，防止模型生成破坏性语句。"""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL 语句不能为空。")
    # 剔除行注释与块注释后检查起始关键字和危险动词
    no_comments = re.sub(r"--[^\n]*", "", cleaned)
    no_comments = re.sub(r"/\*.*?\*/", "", no_comments, flags=re.DOTALL).strip()
    if ";" in no_comments:
        raise ValueError("仅允许执行单条 SQL 查询语句。")
    if not re.match(r"^(SELECT|WITH)\b", no_comments, re.IGNORECASE):
        raise ValueError("安全策略限制：仅支持以 SELECT 或 WITH 开头的只读查询。")
    if FORBIDDEN_SQL_PATTERN.search(no_comments):
        raise ValueError("检测到禁止执行的写操作或结构变更关键字。")
    return cleaned


def execute_readonly_sql(
    sql: str, db_path: Path = DB_PATH, max_rows: int = 200
) -> pd.DataFrame:
    """使用 SQLite 只读 URI 模式安全执行 SQL 查询并返回 DataFrame。"""
    cleaned = validate_readonly_sql(sql)
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        df = pd.read_sql_query(cleaned, conn)
        if len(df) > max_rows:
            df = df.head(max_rows)
        return df
    finally:
        conn.close()


def get_database_schema_summary(db_path: Path = DB_PATH) -> Dict[str, Any]:
    """返回数据库所有表与视图的列结构及样本行数，供 DeepSeek 编写精准 SQL。"""
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT type, name
            FROM sqlite_master
            WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'
            ORDER BY type, name
            """
        )
        objects = cur.fetchall()
        schema: Dict[str, Any] = {"tables": {}, "views": {}}
        for obj_type, name in objects:
            cur.execute(f"PRAGMA table_info({name})")
            cols = [{"name": row[1], "type": row[2]} for row in cur.fetchall()]
            cur.execute(f"SELECT COUNT(*) FROM {name}")
            row_count = cur.fetchone()[0]
            bucket = "tables" if obj_type == "table" else "views"
            schema[bucket][name] = {"row_count": row_count, "columns": cols}
        return schema
    finally:
        conn.close()


def parse_named_queries(sql_file: Path = SQL_DIR / "03_commercial_queries.sql") -> List[Dict[str, str]]:
    """解析带有 `-- @name:` 与 `-- @desc:` 标注的商业分析 SQL 脚本库。"""
    text = sql_file.read_text(encoding="utf-8")
    blocks = re.split(r"(?=^-- @name:\s*)", text, flags=re.MULTILINE)
    queries: List[Dict[str, str]] = []
    for block in blocks:
        name_m = re.search(r"^-- @name:\s*(\S+)", block, flags=re.MULTILINE)
        if not name_m:
            continue
        desc_m = re.search(r"^-- @desc:\s*(.+)", block, flags=re.MULTILINE)
        sql_lines = [
            line for line in block.splitlines()
            if not line.strip().startswith("-- @name:") and not line.strip().startswith("-- @desc:")
        ]
        sql_body = "\n".join(sql_lines).strip().rstrip(";")
        queries.append(
            {
                "name": name_m.group(1).strip(),
                "desc": desc_m.group(1).strip() if desc_m else "",
                "sql": sql_body,
            }
        )
    return queries


def run_all_commercial_queries(export: bool = True) -> Dict[str, Dict[str, Any]]:
    """批量运行全部 8 套商业分析 SQL，导出 CSV 与结构化 JSON 摘要。"""
    SQL_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    queries = parse_named_queries()
    results: Dict[str, Dict[str, Any]] = {}

    for q in queries:
        df = execute_readonly_sql(q["sql"], max_rows=500)
        if export:
            df.to_csv(SQL_EXPORTS_DIR / f"{q['name']}.csv", index=False, encoding="utf-8-sig")
        results[q["name"]] = {
            "desc": q["desc"],
            "row_count": len(df),
            "columns": list(df.columns),
            "records": df.where(pd.notnull(df), None).to_dict(orient="records"),
            "sql": q["sql"],
        }

    if export:
        (SQL_EXPORTS_DIR / "all_sql_results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return results


if __name__ == "__main__":
    res = run_all_commercial_queries(export=True)
    for name, info in res.items():
        print(f"[SQL] {name}: {info['row_count']} rows | {info['desc']}")
