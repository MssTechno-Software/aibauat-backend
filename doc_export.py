# doc_export.py
"""
Builds BRD / SRD Word (.docx) files from the JSON content that the
LLM generated and that is stored in Documentation.DocumentContent.

Works with any JSON shape (dict / list / string), so it keeps working
even if you add or rename sections in the prompts.
"""
import re
from datetime import date

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Inches

PURPLE = RGBColor(121, 19, 118)  # same #791376 as your existing SRS
BLACK = RGBColor(0, 0, 0)

DOC_TITLES = {
    "BRD": "Business Requirements Document",
    "SRD": "Software Requirements Document",
}

TITLE_KEYS = ("ID", "Title", "Name", "Role", "Risk", "Requirement")


# ------------------------------------------------------------------
# Small helpers
# ------------------------------------------------------------------
def _is_scalar(v):
    return v is None or isinstance(v, (str, int, float, bool))


def _text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return str(v)


def _add_runs(paragraph, text):
    """Supports **bold** inside text; everything is black."""
    for part in re.split(r"(\*\*.*?\*\*)", _text(text)):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        else:
            run = paragraph.add_run(part)
        run.font.color.rgb = BLACK


def _shade(cell, hex_fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _cell_write(cell, text, bold=False, color=BLACK):
    cell.text = ""
    p = cell.paragraphs[0]
    if bold:
        run = p.add_run(_text(text))
        run.bold = True
        run.font.color.rgb = color
    else:
        _add_runs(p, text)
    for r in p.runs:
        r.font.size = Pt(10)


def _add_page_number(paragraph):
    run = paragraph.add_run()
    for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)


# ------------------------------------------------------------------
# Generic JSON -> Word renderer
# ------------------------------------------------------------------
def _kv_table(doc, mapping):
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for k, v in mapping.items():
        row = table.add_row().cells
        _cell_write(row[0], k, bold=True)
        _shade(row[0], "F3E5F2")
        _cell_write(row[1], v)
        row[0].width = Inches(1.9)
        row[1].width = Inches(4.6)
    doc.add_paragraph("")


def _grid_table(doc, rows):
    headers = list(rows[0].keys())
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for i, h in enumerate(headers):
        _cell_write(table.rows[0].cells[i], h, bold=True, color=RGBColor(255, 255, 255))
        _shade(table.rows[0].cells[i], "791376")
    for item in rows:
        cells = table.add_row().cells
        for i, h in enumerate(headers):
            _cell_write(cells[i], item.get(h, ""))
    doc.add_paragraph("")


def _render_list(doc, items, level):
    if not items:
        _add_runs(doc.add_paragraph(), "N/A")
        return
    # list of dicts
    if all(isinstance(i, dict) for i in items):
        keys = []
        for i in items:
            for k in i.keys():
                if k not in keys:
                    keys.append(k)
        normalized = [{k: i.get(k, "") for k in keys} for i in items]
        simple = all(_is_scalar(v) for i in normalized for v in i.values())
        if simple and len(keys) <= 4:
            _grid_table(doc, normalized)
            return
        # many columns / nested values -> one block per item
        for n, item in enumerate(normalized, 1):
            title_bits = [_text(item[k]) for k in TITLE_KEYS if k in item and _is_scalar(item[k]) and item[k]]
            title = " - ".join(title_bits[:2]) or f"Item {n}"
            doc.add_heading(title, level=min(level + 1, 4))
            rest = {k: v for k, v in item.items() if k not in TITLE_KEYS or _text(v) not in title}
            _render_dict(doc, rest, level + 1)
        return
    # list of strings / numbers / mixed
    for item in items:
        if _is_scalar(item):
            p = doc.add_paragraph(style="List Bullet")
            _add_runs(p, item)
        elif isinstance(item, dict):
            _render_dict(doc, item, level)
        else:
            _render_list(doc, item, level)


def _render_dict(doc, mapping, level):
    if not mapping:
        return
    if all(_is_scalar(v) for v in mapping.values()):
        _kv_table(doc, mapping)
        return
    for key, value in mapping.items():
        if _is_scalar(value):
            p = doc.add_paragraph()
            r = p.add_run(f"{key}: ")
            r.bold = True
            r.font.color.rgb = BLACK
            _add_runs(p, value)
        else:
            doc.add_heading(str(key), level=min(level + 1, 4))
            _render_value(doc, value, level + 1)


def _render_value(doc, value, level):
    if _is_scalar(value):
        for para in _text(value).split("\n"):
            if para.strip():
                _add_runs(doc.add_paragraph(), para.strip())
    elif isinstance(value, list):
        _render_list(doc, value, level)
    elif isinstance(value, dict):
        _render_dict(doc, value, level)


# ------------------------------------------------------------------
# Public function
# ------------------------------------------------------------------
def build_document(doc_type, content, project, file_path):
    """
    doc_type : "BRD" or "SRD"
    content  : dict loaded from Documentation.DocumentContent
    project  : Project model instance
    file_path: where to save the .docx
    """
    doc_type = doc_type.upper()
    title = DOC_TITLES.get(doc_type, doc_type)
    doc = Document()

    # ---- base styles
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for name, size in (("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12), ("Heading 4", 11)):
        st = doc.styles[name]
        st.font.name = "Calibri"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = PURPLE

    # ---- header / footer
    section = doc.sections[0]
    hp = section.header.paragraphs[0]
    hp.text = f"{title} - {project.ProjectName}"
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.add_run("Page ")
    _add_page_number(fp)

    # ---- cover page
    for _ in range(5):
        doc.add_paragraph("")
    p = doc.add_paragraph()
    r = p.add_run(title)
    r.font.size = Pt(36)
    r.font.bold = True
    r.font.color.rgb = PURPLE
    p = doc.add_paragraph()
    r = p.add_run(project.ProjectName)
    r.font.size = Pt(24)
    r.font.color.rgb = BLACK
    doc.add_paragraph("")
    _kv_table(doc, {
        "Client": project.ClientName,
        "Project Manager": project.ProjectManager,
        "Product Owner": project.ProductOwner,
        "Business Analysts": project.BusinessAnalysts,
        "Date": str(date.today()),
    })
    doc.add_page_break()

    # ---- document control + contents
    content = content or {}
    control = content.get("Document Control")
    if isinstance(control, dict) and control:
        doc.add_heading("Document Control", level=1)
        _render_value(doc, control, 1)

    sections = [(k, v) for k, v in content.items() if k != "Document Control"]
    doc.add_heading("Contents", level=1)
    for n, (k, _) in enumerate(sections, 1):
        doc.add_paragraph(f"{n}. {k}")
    doc.add_page_break()

    # ---- numbered sections
    for n, (key, value) in enumerate(sections, 1):
        doc.add_heading(f"{n}. {key}", level=1)
        _render_value(doc, value, 1)

    doc.save(file_path)
    return file_path