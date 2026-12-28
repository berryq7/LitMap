"""Build a professional Word (.docx) report for a LitMap screening project.

Uses python-docx. The report mirrors the on-screen three-panel report: PRISMA
flow, screening summary, included-study characteristics and excluded studies,
plus the research question and screening criteria. It never embeds the API key
and never includes literature outside the final included/excluded sets.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ACCENT = RGBColor(0xE0, 0x24, 0x6F)
INK = RGBColor(0x22, 0x22, 0x22)
MUTED = RGBColor(0x66, 0x66, 0x66)


def _now_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _shade(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _style_header(cell) -> None:
    cell.paragraphs[0].runs[0].bold = True
    _shade(cell, "F2F2F2")


def _heading(doc, text: str, level: int = 1) -> None:
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.color.rgb = ACCENT if level == 1 else INK


def _table(doc, headers: List[str], rows: List[List[str]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = str(h)
        _style_header(hdr[i])
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = "" if val is None else str(val)


def build_report_docx(
    project_name: str,
    question: str,
    criteria: Dict[str, Any],
    pool: Dict[str, Any],
    included: List[Dict[str, Any]],
    excluded: List[Dict[str, Any]],
    summary: Dict[str, Any],
) -> bytes:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    title = doc.add_heading(f"{project_name} · 系统综述报告", level=0)
    for run in title.runs:
        run.font.color.rgb = INK

    meta = doc.add_paragraph()
    meta_run = meta.add_run(f"由 LitMap 生成 · {_now_date()} · 最终纳入 {summary.get('included', len(included))} 篇")
    meta_run.italic = True
    meta_run.font.color.rgb = MUTED

    if question:
        _heading(doc, "研究问题")
        doc.add_paragraph(question)

    incl = (criteria or {}).get("inclusion") or ""
    excl = (criteria or {}).get("exclusion") or ""
    if incl or excl:
        _heading(doc, "筛选标准")
        if incl:
            doc.add_paragraph(f"纳入：{incl}")
        if excl:
            doc.add_paragraph(f"排除：{excl}")

    _heading(doc, "1. PRISMA 流程")
    _table(doc, ["阶段", "说明", "数量"], [
        ["识别", "数据库检索", str(summary.get("raw", 0))],
        ["筛选", "去重后（重复 " + str(summary.get("duplicates", 0)) + "）", str(summary.get("deduped", 0))],
        ["筛选", "初筛排除", str(summary.get("screened_excluded", 0))],
        ["纳入评估", "全文评估", str(summary.get("assessed", 0))],
        ["纳入", "最终纳入研究", str(summary.get("included", 0))],
    ])

    _heading(doc, "2. 筛选结果总览")
    _table(doc, ["指标", "数值"], [
        ["数据库检索", str(summary.get("raw", 0))],
        ["去重后（重复 " + str(summary.get("duplicates", 0)) + "）", str(summary.get("deduped", 0))],
        ["初筛排除", str(summary.get("screened_excluded", 0))],
        ["全文评估", str(summary.get("assessed", 0))],
        ["最终纳入", str(summary.get("included", 0))],
        ["存疑", str(summary.get("unclear", 0))],
    ])

    _heading(doc, "3. 纳入研究特征表")
    if included:
        _table(doc, ["年份", "ID", "标题", "期刊", "DOI", "关键词"],
               [[r.get("year") or "", r.get("rec_id") or "", r.get("title") or "", r.get("journal") or "",
                 r.get("doi") or "", r.get("author_keywords") or ""] for r in included])
    else:
        doc.add_paragraph("暂无纳入研究。")

    _heading(doc, "4. 排除研究表")
    if excluded:
        _table(doc, ["年份", "ID", "标题", "DOI", "排除理由"],
               [[r.get("year") or "", r.get("rec_id") or "", r.get("title") or "", r.get("doi") or "", r.get("reason") or "未填写理由"] for r in excluded])
    else:
        doc.add_paragraph("暂无排除记录。")

    _heading(doc, "5. 图表复现")
    doc.add_paragraph("图表可用随附的 litmap_pool.csv 配合 litmap_figures.py（Python）或 litmap_figures.R（R）复现。")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
