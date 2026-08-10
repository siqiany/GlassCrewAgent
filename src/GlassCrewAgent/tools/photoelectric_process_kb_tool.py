"""Read-only access to the photoelectric material-process knowledge base.

The database is maintained by the companion Photoelectric detection project.
This adapter intentionally does not rebuild, alter, or copy that database: it
only exposes its curated fabrication evidence to the GlassCrew literature
searcher with row-level provenance preserved.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import sqlite3
from typing import Any

from crewai.tools import tool


DEFAULT_PROCESS_KB_PATH = (
    "/home/shiqiany/AIagent/Photoelectric detection/Agent/outputs/knowledge/"
    "process_knowledge.sqlite3"
)
_TERM_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9.+-]{1,}")


def get_photoelectric_process_kb_path() -> Path:
    """Return the configurable path to the companion project's SQLite database."""
    return Path(
        os.environ.get("PHOTOELECTRIC_PROCESS_KB_PATH", DEFAULT_PROCESS_KB_PATH)
    ).expanduser()


def _normalise_limit(value: Any) -> int:
    try:
        return max(1, min(int(value), 10))
    except (TypeError, ValueError):
        return 5


def _query_terms(query: str) -> set[str]:
    return {
        token.lower()
        for token in _TERM_PATTERN.findall(query)
        if token.lower() not in {"and", "for", "the", "with", "from", "material", "process"}
    }


def _overlap_score(terms: set[str], text: str) -> tuple[int, list[str]]:
    lowered = text.lower()
    matches = sorted(term for term in terms if term in lowered)
    return len(matches), matches


def _format_material(row: sqlite3.Row, matches: list[str]) -> str:
    try:
        import json

        provenance = json.loads(row["raw_json"] or "{}")
    except (TypeError, ValueError):
        provenance = {}
    citation = provenance.get("source_dois") or provenance.get("source_urls") or "未记录"
    return (
        f"### 工艺材料：{row['material_system']} (`{row['material_id']}`)\n"
        f"- 化学式/模板：{row['formula_template'] or '未记录'}\n"
        f"- 光谱范围：{row['spectral_region'] or '未记录'}；响应/截止：{row['cutoff_text'] or '未记录'}\n"
        f"- 生长或合成：{row['growth_route'] or '未记录'}\n"
        f"- 器件工艺/堆栈：{row['device_process'] or '未记录'}\n"
        f"- 衬底：{row['substrate'] or '未记录'}；成熟度：{row['maturity'] or '未记录'}\n"
        f"- 风险标记：{row['hazard_flag'] or '未记录'}；证据等级：{row['evidence_level'] or '未记录'}\n"
        f"- 匹配词：{', '.join(matches)}\n"
        f"- 溯源：`MATERIAL:{row['material_id']}`；DOI/来源：{citation}\n"
    )


def _format_evidence(row: sqlite3.Row, matches: list[str]) -> str:
    citation = row["doi"] or row["source_url"] or "未记录"
    content = (row["content"] or "").replace("\n", " ").strip()
    return (
        f"### 全文工艺证据：{row['title'] or '未命名文献'}\n"
        f"- 年份：{row['publication_year'] or '未记录'}；DOI/链接：{citation}\n"
        f"- 工艺关键词：{row['keywords'] or '未记录'}\n"
        f"- 证据摘录：{content[:700]}{'…' if len(content) > 700 else ''}\n"
        f"- 匹配词：{', '.join(matches)}\n"
        f"- 溯源：`{row['evidence_id']}`\n"
    )


@tool("Search Photoelectric Process Knowledge Base")
def search_photoelectric_process_knowledge(query: str, limit: int = 5) -> str:
    """Search the curated photoelectric material-process knowledge base.

    Use this for fabrication routes, detector stacks, substrates, spectral
    ranges, hazards, and source-backed process evidence for photoelectric
    materials. Results are read-only and retain database evidence IDs, DOIs,
    and source URLs. This is process evidence for the cited material systems;
    do not claim it is automatically applicable to a newly generated glass
    composition without a material-specific validation step.

    Args:
        query: Specific material, detector type, process, or target spectrum.
        limit: Maximum number of records, from 1 to 10.
    """
    query = str(query or "").strip()
    if not query:
        return "请输入具体的材料、光谱范围、器件类型或工艺关键词后再检索。"

    database_path = get_photoelectric_process_kb_path()
    if not database_path.is_file():
        return (
            "光电工艺知识库不可用：未找到 SQLite 数据库。"
            "请设置 PHOTOELECTRIC_PROCESS_KB_PATH，当前路径为 "
            f"`{database_path}`。"
        )

    terms = _query_terms(query)
    if not terms:
        return "检索词中缺少可用于匹配的材料或工艺关键词，请使用英文材料名、化学式或工艺术语。"

    try:
        database_uri = f"file:{database_path.resolve().as_posix()}?mode=ro"
        with sqlite3.connect(database_uri, uri=True) as connection:
            connection.row_factory = sqlite3.Row
            materials = connection.execute("SELECT * FROM materials").fetchall()
            evidence = connection.execute(
                "SELECT * FROM evidence WHERE evidence_kind = 'process_mention'"
            ).fetchall()
    except sqlite3.Error as error:
        return f"读取光电工艺知识库失败：{error}"

    ranked_materials = []
    for row in materials:
        searchable = " ".join(
            str(row[field] or "")
            for field in (
                "material_id", "material_system", "formula_template", "category", "spectral_region",
                "growth_route", "device_process", "architectures", "substrate",
            )
        )
        score, matches = _overlap_score(terms, searchable)
        if score:
            ranked_materials.append((score, row, matches))

    ranked_evidence = []
    for row in evidence:
        searchable = " ".join(str(row[field] or "") for field in ("title", "keywords", "content"))
        score, matches = _overlap_score(terms, searchable)
        if score:
            ranked_evidence.append((score, row, matches))

    ranked_materials.sort(key=lambda item: (item[0], item[1]["maturity"] or ""), reverse=True)
    ranked_evidence.sort(
        key=lambda item: (item[0], item[1]["publication_year"] or 0), reverse=True
    )
    # Leave room for a primary-text process record whenever the query matches one.
    selected = ranked_materials[: min(2, _normalise_limit(limit))]
    remaining = _normalise_limit(limit) - len(selected)
    selected_evidence = ranked_evidence[:remaining]

    if not selected and not selected_evidence:
        return (
            "光电工艺知识库中没有与该检索词直接匹配的记录。"
            "请尝试英文材料体系、化学式、器件类型或工艺关键词。"
        )

    output = [
        "## 光电工艺知识库检索结果（只读、可追溯）",
        f"检索：{query}",
        "以下工艺证据只适用于所引材料体系；对新玻璃配方必须另行验证。",
    ]
    output.extend(_format_material(row, matches) for _, row, matches in selected)
    output.extend(_format_evidence(row, matches) for _, row, matches in selected_evidence)
    return "\n".join(output)
