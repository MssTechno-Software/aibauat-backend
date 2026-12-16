# # doc_export.py
# """
# Builds professional BRD / SRD Word (.docx) files from the JSON that is stored in
# Documentation.DocumentContent.

# Features
#   * cover page, revision history, sign-off table, contents list
#   * numbered sections (1., 1.1 ...) with consistent heading styles
#   * tables with shaded header rows, repeated header row, sensible column widths
#   * "Page X of Y" footer and document title header
#   * diagrams (System Diagram / ERD / Mermaid) appended to the SRD as an appendix
#     (a diagram that fails to render is skipped silently - no error text in the file)
#   * works with any JSON shape, so prompt changes never break the export
# """
# import os
# import re
# from datetime import date

# from docx import Document
# from docx.enum.table import WD_TABLE_ALIGNMENT
# from docx.enum.text import WD_ALIGN_PARAGRAPH
# from docx.oxml import OxmlElement
# from docx.oxml.ns import qn
# from docx.shared import Pt, RGBColor, Inches

# PURPLE = RGBColor(121, 19, 118)  # #791376
# BLACK = RGBColor(0, 0, 0)
# WHITE = RGBColor(255, 255, 255)
# GREY = RGBColor(89, 89, 89)

# DOC_TITLES = {
#     "BRD": "Business Requirements Document",
#     "SRD": "Software Requirements Document",
# }

# TITLE_KEYS = ("ID", "Title", "Name", "Role", "Risk", "Requirement", "Milestone", "Term")
# NARROW_HEADERS = {"id", "priority", "impact", "probability", "interest", "influence",
#                   "method", "version", "date", "type", "category", "owner", "auth", "target",
#                   "timeframe", "baseline", "linked objective", "applies to"}
# PAGE_WIDTH_IN = 6.5


# # ------------------------------------------------------------------
# # Small helpers
# # ------------------------------------------------------------------
# def _is_scalar(v):
#     return v is None or isinstance(v, (str, int, float, bool))


# def _text(v):
#     if v is None:
#         return ""
#     if isinstance(v, bool):
#         return "Yes" if v else "No"
#     return str(v)


# def _short_list_inline(v):
#     """['BR-001', 'BR-002'] -> 'BR-001, BR-002' (only for short lists of short strings)."""
#     if isinstance(v, list) and v and len(v) <= 10 and all(_is_scalar(i) for i in v):
#         if all(len(_text(i)) <= 28 for i in v):
#             return ", ".join(_text(i) for i in v)
#     return None


# def _add_runs(paragraph, text, size=None, color=BLACK):
#     """Supports **bold** inside text."""
#     for part in re.split(r"(\*\*.*?\*\*)", _text(text)):
#         if not part:
#             continue
#         if part.startswith("**") and part.endswith("**") and len(part) > 4:
#             run = paragraph.add_run(part[2:-2])
#             run.bold = True
#         else:
#             run = paragraph.add_run(part)
#         run.font.color.rgb = color
#         if size:
#             run.font.size = Pt(size)


# def _shade(cell, hex_fill):
#     tc_pr = cell._tc.get_or_add_tcPr()
#     shd = OxmlElement("w:shd")
#     shd.set(qn("w:val"), "clear")
#     shd.set(qn("w:color"), "auto")
#     shd.set(qn("w:fill"), hex_fill)
#     tc_pr.append(shd)


# def _cell_write(cell, text, bold=False, color=BLACK, size=10):
#     cell.text = ""
#     p = cell.paragraphs[0]
#     p.paragraph_format.space_after = Pt(2)
#     p.paragraph_format.space_before = Pt(2)
#     if bold:
#         run = p.add_run(_text(text))
#         run.bold = True
#         run.font.color.rgb = color
#         run.font.size = Pt(size)
#     else:
#         lines = _text(text).split("\n")
#         _add_runs(p, lines[0], size=size, color=color)
#         for extra in lines[1:]:
#             p2 = cell.add_paragraph()
#             p2.paragraph_format.space_after = Pt(2)
#             _add_runs(p2, extra, size=size, color=color)


# def _repeat_header(row):
#     tr_pr = row._tr.get_or_add_trPr()
#     el = OxmlElement("w:tblHeader")
#     el.set(qn("w:val"), "true")
#     tr_pr.append(el)


# def _no_split(row):
#     tr_pr = row._tr.get_or_add_trPr()
#     el = OxmlElement("w:cantSplit")
#     el.set(qn("w:val"), "true")
#     tr_pr.append(el)


# def _add_field(paragraph, instruction):
#     """Inserts a Word field such as PAGE or NUMPAGES."""
#     def _fld(kind):
#         r = paragraph.add_run()
#         el = OxmlElement("w:fldChar")
#         el.set(qn("w:fldCharType"), kind)
#         r._r.append(el)
#         return r

#     _fld("begin")
#     r = paragraph.add_run()
#     instr = OxmlElement("w:instrText")
#     instr.set(qn("xml:space"), "preserve")
#     instr.text = f" {instruction} "
#     r._r.append(instr)
#     _fld("separate")
#     paragraph.add_run("1")
#     _fld("end")


# def _col_widths(headers, rows):
#     weights = []
#     for i, h in enumerate(headers):
#         lens = [len(_text(r.get(h, ""))) for r in rows] or [10]
#         avg = sum(lens) / len(lens)
#         if h.lower() in NARROW_HEADERS:
#             w = min(max(avg, len(h)), 14) + 3
#         else:
#             w = min(max(avg, len(h)), 60) + 4
#         weights.append(w)
#     total = sum(weights) or 1
#     return [Inches(PAGE_WIDTH_IN * w / total) for w in weights]


# # ------------------------------------------------------------------
# # Tables
# # ------------------------------------------------------------------
# def _kv_table(doc, mapping):
#     table = doc.add_table(rows=0, cols=2)
#     table.style = "Table Grid"
#     table.alignment = WD_TABLE_ALIGNMENT.CENTER
#     table.autofit = False
#     for k, v in mapping.items():
#         inline = _short_list_inline(v)
#         value = inline if inline is not None else v
#         if isinstance(value, list):
#             value = "\n".join(f"• {_text(i)}" for i in value)
#         row = table.add_row()
#         _no_split(row)
#         cells = row.cells
#         _cell_write(cells[0], k, bold=True)
#         _shade(cells[0], "F3E5F2")
#         _cell_write(cells[1], value)
#         cells[0].width = Inches(1.9)
#         cells[1].width = Inches(4.6)
#     if len(table.rows) <= 14:
#         for row in table.rows[:-1]:
#             for cell in row.cells:
#                 for para in cell.paragraphs:
#                     para.paragraph_format.keep_with_next = True
#     doc.add_paragraph("")


# def _grid_table(doc, rows):
#     headers = list(rows[0].keys())
#     n = len(headers)
#     size = 10 if n <= 4 else (9 if n <= 6 else 8)
#     table = doc.add_table(rows=1, cols=n)
#     table.style = "Table Grid"
#     table.alignment = WD_TABLE_ALIGNMENT.CENTER
#     table.autofit = False
#     widths = _col_widths(headers, rows)
#     head = table.rows[0]
#     _repeat_header(head)
#     for i, h in enumerate(headers):
#         _cell_write(head.cells[i], h, bold=True, color=WHITE, size=size)
#         _shade(head.cells[i], "791376")
#         head.cells[i].width = widths[i]
#     for item in rows:
#         row = table.add_row()
#         _no_split(row)
#         for i, h in enumerate(headers):
#             value = item.get(h, "")
#             inline = _short_list_inline(value)
#             if inline is not None:
#                 value = inline
#             elif isinstance(value, list):
#                 value = "\n".join(f"• {_text(x)}" for x in value)
#             _cell_write(row.cells[i], value, size=size)
#             row.cells[i].width = widths[i]
#     doc.add_paragraph("")


# # ------------------------------------------------------------------
# # Generic JSON -> Word renderer
# # ------------------------------------------------------------------
# def _heading(doc, text, level):
#     return doc.add_heading(_text(text), level=min(max(level, 1), 4))


# def _bullets(doc, items, level_indent=0):
#     for item in items:
#         p = doc.add_paragraph(style="List Bullet")
#         if level_indent:
#             p.paragraph_format.left_indent = Inches(0.25 + 0.25 * level_indent)
#         _add_runs(p, item)
#         p.paragraph_format.space_after = Pt(2)


# def _render_list(doc, items, depth, prefix):
#     if not items:
#         _add_runs(doc.add_paragraph(), "None identified.")
#         return

#     if all(isinstance(i, dict) for i in items):
#         keys = []
#         for i in items:
#             for k in i.keys():
#                 if k not in keys:
#                     keys.append(k)
#         normalized = [{k: i.get(k, "") for k in keys} for i in items]
#         simple = all(
#             _is_scalar(v) or _short_list_inline(v) is not None
#             for i in normalized for v in i.values()
#         )
#         if simple and len(keys) <= 8:
#             _grid_table(doc, normalized)
#             return
#         for n, item in enumerate(normalized, 1):
#             title_bits = [
#                 _text(item[k]) for k in TITLE_KEYS
#                 if k in item and _is_scalar(item[k]) and item[k]
#             ]
#             title = " - ".join(title_bits[:2]) or f"Item {n}"
#             _heading(doc, title, depth)
#             rest = {k: v for k, v in item.items()
#                     if not (k in TITLE_KEYS and _is_scalar(v) and _text(v) and _text(v) in title)}
#             _render_dict(doc, rest, depth + 1, "")
#         return

#     plain = [i for i in items if _is_scalar(i)]
#     if len(plain) == len(items):
#         _bullets(doc, items)
#         return
#     for item in items:
#         if _is_scalar(item):
#             _bullets(doc, [item])
#         elif isinstance(item, dict):
#             _render_dict(doc, item, depth, prefix)
#         else:
#             _render_list(doc, item, depth, prefix)


# def _render_dict(doc, mapping, depth, prefix):
#     if not mapping:
#         return
#     inline_scalars = {}
#     complex_items = []
#     for k, v in mapping.items():
#         if _is_scalar(v) or _short_list_inline(v) is not None:
#             inline_scalars[k] = v
#         else:
#             complex_items.append((k, v))

#     if inline_scalars:
#         _kv_table(doc, inline_scalars)

#     for m, (key, value) in enumerate(complex_items, 1):
#         if depth <= 2:
#             label = f"{prefix}.{m} {key}" if prefix else str(key)
#             _heading(doc, label, depth)
#             _render_value(doc, value, depth + 1, f"{prefix}.{m}" if prefix else "")
#         else:
#             # deeper levels: bold label instead of another heading
#             p = doc.add_paragraph()
#             r = p.add_run(f"{key}:")
#             r.bold = True
#             r.font.color.rgb = PURPLE
#             p.paragraph_format.space_after = Pt(2)
#             p.paragraph_format.keep_with_next = True
#             _render_value(doc, value, depth + 1, "")


# def _render_value(doc, value, depth, prefix=""):
#     if _is_scalar(value):
#         for para in _text(value).split("\n"):
#             if para.strip():
#                 p = doc.add_paragraph()
#                 _add_runs(p, para.strip())
#                 p.paragraph_format.space_after = Pt(6)
#     elif isinstance(value, list):
#         _render_list(doc, value, depth, prefix)
#     elif isinstance(value, dict):
#         _render_dict(doc, value, depth, prefix)


# # ------------------------------------------------------------------
# # Diagrams (SRD appendix)
# # ------------------------------------------------------------------
# def _diagram_image(project_id, diagram):
#     """Returns (title, absolute_image_path) or None. Never raises."""
#     try:
#         from services_v2 import generate_mermaid_diagram, generate_uml_diagram
#         title = (diagram.get("DiagramType") or "Diagram").strip()
#         data = (diagram.get("DiagramData") or "").strip()
#         if not data:
#             return None
#         safe = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{title}_{project_id}")
#         if "mermaid" in title.lower():
#             url = generate_mermaid_diagram(safe, data)
#         else:
#             url = generate_uml_diagram(safe, data)
#         if not url:
#             return None
#         path = os.path.join(os.getcwd(), *url.lstrip("/").replace("\\", "/").split("/"))
#         if not os.path.isfile(path):
#             return None
#         from PIL import Image
#         with Image.open(path) as img:
#             img.verify()
#         return title, path
#     except Exception as exc:  # noqa: BLE001
#         print(f"Diagram skipped: {exc}")
#         return None


# def _add_picture_fit(doc, path, max_w=6.3, max_h=8.2):
#     from PIL import Image
#     with Image.open(path) as img:
#         w, h = img.size
#     width = max_w
#     height = width * h / w
#     if height > max_h:
#         height = max_h
#         width = height * w / h
#     doc.add_picture(path, width=Inches(width))
#     doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER


# def _add_diagram_appendix(doc, project_id, diagrams, letter):
#     rendered = []
#     for d in diagrams or []:
#         res = _diagram_image(project_id, d)
#         if res:
#             rendered.append(res)
#     if not rendered:
#         return None
#     doc.add_page_break()
#     _heading(doc, f"Appendix {letter}. System Architecture Diagrams", 1)
#     for n, (title, path) in enumerate(rendered, 1):
#         _heading(doc, f"Figure {n}: {title}", 2)
#         try:
#             _add_picture_fit(doc, path)
#         except Exception as exc:  # noqa: BLE001
#             print(f"Could not embed {title}: {exc}")
#     return f"Appendix {letter}. System Architecture Diagrams"


# def _add_uploaded_images(doc, project_id, letter):
#     folder = os.path.join(os.getcwd(), "uploads", str(project_id))
#     if not os.path.isdir(folder):
#         return None
#     exts = (".png", ".jpg", ".jpeg", ".bmp", ".gif")
#     images = sorted(f for f in os.listdir(folder) if f.lower().endswith(exts))
#     added = 0
#     for name in images:
#         try:
#             if added == 0:
#                 doc.add_page_break()
#                 _heading(doc, f"Appendix {letter}. Application Design", 1)
#             _add_picture_fit(doc, os.path.join(folder, name))
#             added += 1
#         except Exception as exc:  # noqa: BLE001
#             print(f"Could not embed upload {name}: {exc}")
#     return f"Appendix {letter}. Application Design" if added else None


# # ------------------------------------------------------------------
# # Public function
# # ------------------------------------------------------------------
# def _style_document(doc, title, project_name):
#     normal = doc.styles["Normal"]
#     normal.font.name = "Calibri"
#     normal.font.size = Pt(11)
#     normal.paragraph_format.space_after = Pt(6)
#     for name, size in (("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12), ("Heading 4", 11)):
#         st = doc.styles[name]
#         st.font.name = "Calibri"
#         st.font.size = Pt(size)
#         st.font.bold = True
#         st.font.color.rgb = PURPLE
#         st.paragraph_format.space_before = Pt(14 if name == "Heading 1" else 10)
#         st.paragraph_format.space_after = Pt(6)
#         st.paragraph_format.keep_with_next = True

#     for section in doc.sections:
#         section.left_margin = section.right_margin = Inches(1)
#         section.top_margin = section.bottom_margin = Inches(0.9)
#         hp = section.header.paragraphs[0]
#         hp.text = ""
#         run = hp.add_run(f"{title} - {project_name}")
#         run.font.size = Pt(9)
#         run.font.color.rgb = GREY
#         hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
#         fp = section.footer.paragraphs[0]
#         fp.text = ""
#         fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
#         fp.add_run("Page ").font.size = Pt(9)
#         _add_field(fp, "PAGE")
#         fp.add_run(" of ").font.size = Pt(9)
#         _add_field(fp, "NUMPAGES")


# def build_document(doc_type, content, project, file_path, diagrams=None):
#     """
#     doc_type : "BRD" or "SRD"
#     content  : dict loaded from Documentation.DocumentContent
#     project  : Project model instance
#     file_path: where to save the .docx
#     diagrams : optional list of {"DiagramType":..., "DiagramData":...} (SRD only)
#     """
#     doc_type = doc_type.upper()
#     title = DOC_TITLES.get(doc_type, doc_type)
#     content = content or {}
#     doc = Document()
#     _style_document(doc, title, project.ProjectName)

#     control = content.get("Document Control") if isinstance(content.get("Document Control"), dict) else {}
#     version = _text(control.get("Version") or "1.0")
#     status = _text(control.get("Status") or "Draft")
#     author = _text(control.get("Author") or ("Business Analyst" if doc_type == "BRD" else "Systems Analyst"))
#     today = str(date.today())

#     # ---- cover page
#     for _ in range(4):
#         doc.add_paragraph("")
#     p = doc.add_paragraph()
#     r = p.add_run(title)
#     r.font.size = Pt(34)
#     r.font.bold = True
#     r.font.color.rgb = PURPLE
#     p = doc.add_paragraph()
#     r = p.add_run(project.ProjectName)
#     r.font.size = Pt(24)
#     r.font.color.rgb = BLACK
#     doc.add_paragraph("")
#     _kv_table(doc, {
#         "Client": project.ClientName,
#         "Project Manager": project.ProjectManager,
#         "Product Owner": project.ProductOwner,
#         "Business Analysts": project.BusinessAnalysts,
#         "Document Version": version,
#         "Status": status,
#         "Date": today,
#     })
#     doc.add_page_break()

#     # ---- revision history + sign-off + contents
#     _heading(doc, "Revision History", 1)
#     _grid_table(doc, [{
#         "Version": version, "Date": today, "Author": author,
#         "Description": "Initial draft generated from client requirements",
#     }])

#     _heading(doc, "Review and Sign-off", 1)
#     _grid_table(doc, [
#         {"Role": "Client Representative", "Name": project.ClientName, "Signature": "", "Date": ""},
#         {"Role": "Product Owner", "Name": project.ProductOwner, "Signature": "", "Date": ""},
#         {"Role": "Project Manager", "Name": project.ProjectManager, "Signature": "", "Date": ""},
#         {"Role": "Business Analyst", "Name": project.BusinessAnalysts, "Signature": "", "Date": ""},
#     ])

#     sections = [(k, v) for k, v in content.items() if k != "Document Control"]
#     _heading(doc, "Contents", 1)
#     for n, (k, v) in enumerate(sections, 1):
#         p = doc.add_paragraph()
#         run = p.add_run(f"{n}. {k}")
#         run.bold = True
#         p.paragraph_format.space_after = Pt(1)
#         if isinstance(v, dict):
#             complex_keys = [sub for sub in v.keys()
#                             if not (_is_scalar(v[sub]) or _short_list_inline(v[sub]) is not None)]
#             for m, sub in enumerate(complex_keys, 1):
#                 sp = doc.add_paragraph(f"{n}.{m} {sub}")
#                 sp.paragraph_format.left_indent = Inches(0.35)
#                 sp.paragraph_format.space_after = Pt(0)
#     doc.add_page_break()

#     # ---- document control block
#     if control:
#         _heading(doc, "Document Control", 1)
#         _render_value(doc, control, 2, "")

#     # ---- numbered sections
#     for n, (key, value) in enumerate(sections, 1):
#         _heading(doc, f"{n}. {key}", 1)
#         _render_value(doc, value, 2, str(n))

#     # ---- appendices (SRD only)
#     if doc_type == "SRD":
#         letter_code = ord("A")
#         appendix = _add_diagram_appendix(doc, project.ProjectID, diagrams, chr(letter_code))
#         if appendix:
#             letter_code += 1
#         _add_uploaded_images(doc, project.ProjectID, chr(letter_code))

#     doc.save(file_path)
#     return file_path

"""
Builds professional BRD / SRD Word (.docx) files from the JSON that is stored in
Documentation.DocumentContent.

Features
  * cover page, revision history, sign-off table, contents list
  * numbered sections (1., 1.1 ...) with consistent heading styles
  * tables with shaded header rows, repeated header row, sensible column widths
  * "Page X of Y" footer and document title header
  * diagrams (System Diagram / ERD / Mermaid) appended to the SRD as an appendix
    (a diagram that fails to render is skipped silently - no error text in the file)
  * works with any JSON shape, so prompt changes never break the export
"""
import os
import re
from datetime import date

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Inches

# ---- RAISE theme colours (taken from the logo) ----
THEME_HEX = "005051"        # dark teal  -> headings, table header, cover title
THEME_LIGHT_HEX = "E3F0EF"  # light teal -> label cells in key/value tables
ACCENT_HEX = "C8962E"       # gold       -> accent (cover line, header line)
PURPLE = RGBColor(0, 80, 81)  # kept the same name so no other code changes (now dark teal #005051)
GOLD = RGBColor(200, 150, 46)  # #C8962E
BLACK = RGBColor(0, 0, 0)
WHITE = RGBColor(255, 255, 255)
GREY = RGBColor(89, 89, 89)

DOC_TITLES = {
    "BRD": "Business Requirements Document",
    "SRD": "Software Requirements Document",
}

TITLE_KEYS = ("ID", "Title", "Name", "Role", "Risk", "Requirement", "Milestone", "Term")
NARROW_HEADERS = {"id", "priority", "impact", "probability", "interest", "influence",
                  "method", "version", "date", "type", "category", "owner", "auth", "target",
                  "timeframe", "baseline", "linked objective", "applies to"}
PAGE_WIDTH_IN = 6.5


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


def _short_list_inline(v):
    """['BR-001', 'BR-002'] -> 'BR-001, BR-002' (only for short lists of short strings)."""
    if isinstance(v, list) and v and len(v) <= 10 and all(_is_scalar(i) for i in v):
        if all(len(_text(i)) <= 28 for i in v):
            return ", ".join(_text(i) for i in v)
    return None


def _add_runs(paragraph, text, size=None, color=BLACK):
    """Supports **bold** inside text."""
    for part in re.split(r"(\*\*.*?\*\*)", _text(text)):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        else:
            run = paragraph.add_run(part)
        run.font.color.rgb = color
        if size:
            run.font.size = Pt(size)


def _shade(cell, hex_fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _cell_write(cell, text, bold=False, color=BLACK, size=10):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(2)
    if bold:
        run = p.add_run(_text(text))
        run.bold = True
        run.font.color.rgb = color
        run.font.size = Pt(size)
    else:
        lines = _text(text).split("\n")
        _add_runs(p, lines[0], size=size, color=color)
        for extra in lines[1:]:
            p2 = cell.add_paragraph()
            p2.paragraph_format.space_after = Pt(2)
            _add_runs(p2, extra, size=size, color=color)


def _repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def _no_split(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:cantSplit")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def _add_field(paragraph, instruction):
    """Inserts a Word field such as PAGE or NUMPAGES."""
    def _fld(kind):
        r = paragraph.add_run()
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), kind)
        r._r.append(el)
        return r

    _fld("begin")
    r = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    r._r.append(instr)
    _fld("separate")
    paragraph.add_run("1")
    _fld("end")


def _col_widths(headers, rows):
    weights = []
    for i, h in enumerate(headers):
        lens = [len(_text(r.get(h, ""))) for r in rows] or [10]
        avg = sum(lens) / len(lens)
        if h.lower() in NARROW_HEADERS:
            w = min(max(avg, len(h)), 14) + 3
        else:
            w = min(max(avg, len(h)), 60) + 4
        weights.append(w)
    total = sum(weights) or 1
    return [Inches(PAGE_WIDTH_IN * w / total) for w in weights]


# ------------------------------------------------------------------
# Tables
# ------------------------------------------------------------------
def _kv_table(doc, mapping):
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for k, v in mapping.items():
        inline = _short_list_inline(v)
        value = inline if inline is not None else v
        if isinstance(value, list):
            value = "\n".join(f"• {_text(i)}" for i in value)
        row = table.add_row()
        _no_split(row)
        cells = row.cells
        _cell_write(cells[0], k, bold=True)
        _shade(cells[0], THEME_LIGHT_HEX)
        _cell_write(cells[1], value)
        cells[0].width = Inches(1.9)
        cells[1].width = Inches(4.6)
    if len(table.rows) <= 14:
        for row in table.rows[:-1]:
            for cell in row.cells:
                for para in cell.paragraphs:
                    para.paragraph_format.keep_with_next = True
    doc.add_paragraph("")


def _grid_table(doc, rows):
    headers = list(rows[0].keys())
    n = len(headers)
    size = 10 if n <= 4 else (9 if n <= 6 else 8)
    table = doc.add_table(rows=1, cols=n)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = _col_widths(headers, rows)
    head = table.rows[0]
    _repeat_header(head)
    for i, h in enumerate(headers):
        _cell_write(head.cells[i], h, bold=True, color=WHITE, size=size)
        _shade(head.cells[i], THEME_HEX)
        head.cells[i].width = widths[i]
    for item in rows:
        row = table.add_row()
        _no_split(row)
        for i, h in enumerate(headers):
            value = item.get(h, "")
            inline = _short_list_inline(value)
            if inline is not None:
                value = inline
            elif isinstance(value, list):
                value = "\n".join(f"• {_text(x)}" for x in value)
            _cell_write(row.cells[i], value, size=size)
            row.cells[i].width = widths[i]
    doc.add_paragraph("")


# ------------------------------------------------------------------
# Generic JSON -> Word renderer
# ------------------------------------------------------------------
def _heading(doc, text, level):
    return doc.add_heading(_text(text), level=min(max(level, 1), 4))


def _bullets(doc, items, level_indent=0):
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        if level_indent:
            p.paragraph_format.left_indent = Inches(0.25 + 0.25 * level_indent)
        _add_runs(p, item)
        p.paragraph_format.space_after = Pt(2)


def _render_list(doc, items, depth, prefix):
    if not items:
        _add_runs(doc.add_paragraph(), "None identified.")
        return

    if all(isinstance(i, dict) for i in items):
        keys = []
        for i in items:
            for k in i.keys():
                if k not in keys:
                    keys.append(k)
        normalized = [{k: i.get(k, "") for k in keys} for i in items]
        simple = all(
            _is_scalar(v) or _short_list_inline(v) is not None
            for i in normalized for v in i.values()
        )
        if simple and len(keys) <= 8:
            _grid_table(doc, normalized)
            return
        for n, item in enumerate(normalized, 1):
            title_bits = [
                _text(item[k]) for k in TITLE_KEYS
                if k in item and _is_scalar(item[k]) and item[k]
            ]
            title = " - ".join(title_bits[:2]) or f"Item {n}"
            _heading(doc, title, depth)
            rest = {k: v for k, v in item.items()
                    if not (k in TITLE_KEYS and _is_scalar(v) and _text(v) and _text(v) in title)}
            _render_dict(doc, rest, depth + 1, "")
        return

    plain = [i for i in items if _is_scalar(i)]
    if len(plain) == len(items):
        _bullets(doc, items)
        return
    for item in items:
        if _is_scalar(item):
            _bullets(doc, [item])
        elif isinstance(item, dict):
            _render_dict(doc, item, depth, prefix)
        else:
            _render_list(doc, item, depth, prefix)


def _render_dict(doc, mapping, depth, prefix):
    if not mapping:
        return
    inline_scalars = {}
    complex_items = []
    for k, v in mapping.items():
        if _is_scalar(v) or _short_list_inline(v) is not None:
            inline_scalars[k] = v
        else:
            complex_items.append((k, v))

    if inline_scalars:
        _kv_table(doc, inline_scalars)

    for m, (key, value) in enumerate(complex_items, 1):
        if depth <= 2:
            label = f"{prefix}.{m} {key}" if prefix else str(key)
            _heading(doc, label, depth)
            _render_value(doc, value, depth + 1, f"{prefix}.{m}" if prefix else "")
        else:
            # deeper levels: bold label instead of another heading
            p = doc.add_paragraph()
            r = p.add_run(f"{key}:")
            r.bold = True
            r.font.color.rgb = PURPLE
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            _render_value(doc, value, depth + 1, "")


def _render_value(doc, value, depth, prefix=""):
    if _is_scalar(value):
        for para in _text(value).split("\n"):
            if para.strip():
                p = doc.add_paragraph()
                _add_runs(p, para.strip())
                p.paragraph_format.space_after = Pt(6)
    elif isinstance(value, list):
        _render_list(doc, value, depth, prefix)
    elif isinstance(value, dict):
        _render_dict(doc, value, depth, prefix)


# ------------------------------------------------------------------
# Diagrams (SRD appendix)
# ------------------------------------------------------------------
def _diagram_image(project_id, diagram):
    """Returns (title, absolute_image_path) or None. Never raises."""
    try:
        from services_v2 import generate_mermaid_diagram, generate_uml_diagram
        title = (diagram.get("DiagramType") or "Diagram").strip()
        data = (diagram.get("DiagramData") or "").strip()
        if not data:
            return None
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{title}_{project_id}")
        if "mermaid" in title.lower():
            url = generate_mermaid_diagram(safe, data)
        else:
            url = generate_uml_diagram(safe, data)
        if not url:
            return None
        path = os.path.join(os.getcwd(), *url.lstrip("/").replace("\\", "/").split("/"))
        if not os.path.isfile(path):
            return None
        from PIL import Image
        with Image.open(path) as img:
            img.verify()
        return title, path
    except Exception as exc:  # noqa: BLE001
        print(f"Diagram skipped: {exc}")
        return None


def _add_picture_fit(doc, path, max_w=6.3, max_h=8.2):
    from PIL import Image
    with Image.open(path) as img:
        w, h = img.size
    width = max_w
    height = width * h / w
    if height > max_h:
        height = max_h
        width = height * w / h
    doc.add_picture(path, width=Inches(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER


def _add_diagram_appendix(doc, project_id, diagrams, letter):
    rendered = []
    for d in diagrams or []:
        res = _diagram_image(project_id, d)
        if res:
            rendered.append(res)
    if not rendered:
        return None
    doc.add_page_break()
    _heading(doc, f"Appendix {letter}. System Architecture Diagrams", 1)
    for n, (title, path) in enumerate(rendered, 1):
        _heading(doc, f"Figure {n}: {title}", 2)
        try:
            _add_picture_fit(doc, path)
        except Exception as exc:  # noqa: BLE001
            print(f"Could not embed {title}: {exc}")
    return f"Appendix {letter}. System Architecture Diagrams"


def _add_uploaded_images(doc, project_id, letter):
    folder = os.path.join(os.getcwd(), "uploads", str(project_id))
    if not os.path.isdir(folder):
        return None
    exts = (".png", ".jpg", ".jpeg", ".bmp", ".gif")
    images = sorted(f for f in os.listdir(folder) if f.lower().endswith(exts))
    added = 0
    for name in images:
        try:
            if added == 0:
                doc.add_page_break()
                _heading(doc, f"Appendix {letter}. Application Design", 1)
            _add_picture_fit(doc, os.path.join(folder, name))
            added += 1
        except Exception as exc:  # noqa: BLE001
            print(f"Could not embed upload {name}: {exc}")
    return f"Appendix {letter}. Application Design" if added else None


# ------------------------------------------------------------------
# Public function
# ------------------------------------------------------------------
def _style_document(doc, title, project_name):
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    for name, size in (("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12), ("Heading 4", 11)):
        st = doc.styles[name]
        st.font.name = "Calibri"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = PURPLE
        st.paragraph_format.space_before = Pt(14 if name == "Heading 1" else 10)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True
        if name == "Heading 1":  # gold underline under main headings
            ppr = st.element.get_or_add_pPr()
            bdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "8")
            bottom.set(qn("w:space"), "2")
            bottom.set(qn("w:color"), ACCENT_HEX)
            bdr.append(bottom)
            ppr.append(bdr)

    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(1)
        section.top_margin = section.bottom_margin = Inches(0.9)
        hp = section.header.paragraphs[0]
        hp.text = ""
        run = hp.add_run(f"{title} - {project_name}")
        run.font.size = Pt(9)
        run.font.color.rgb = GREY
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        fp = section.footer.paragraphs[0]
        fp.text = ""
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fp.add_run("Page ").font.size = Pt(9)
        _add_field(fp, "PAGE")
        fp.add_run(" of ").font.size = Pt(9)
        _add_field(fp, "NUMPAGES")


def build_document(doc_type, content, project, file_path, diagrams=None):
    """
    doc_type : "BRD" or "SRD"
    content  : dict loaded from Documentation.DocumentContent
    project  : Project model instance
    file_path: where to save the .docx
    diagrams : optional list of {"DiagramType":..., "DiagramData":...} (SRD only)
    """
    doc_type = doc_type.upper()
    title = DOC_TITLES.get(doc_type, doc_type)
    content = content or {}
    doc = Document()
    _style_document(doc, title, project.ProjectName)

    control = content.get("Document Control") if isinstance(content.get("Document Control"), dict) else {}
    version = _text(control.get("Version") or "1.0")
    status = _text(control.get("Status") or "Draft")
    author = _text(control.get("Author") or ("Business Analyst" if doc_type == "BRD" else "Systems Analyst"))
    today = str(date.today())

    # ---- cover page
    for _ in range(4):
        doc.add_paragraph("")
    p = doc.add_paragraph()
    r = p.add_run(title)
    r.font.size = Pt(34)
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
        "Document Version": version,
        "Status": status,
        "Date": today,
    })
    doc.add_page_break()

    # ---- revision history + sign-off + contents
    _heading(doc, "Revision History", 1)
    _grid_table(doc, [{
        "Version": version, "Date": today, "Author": author,
        "Description": "Initial draft generated from client requirements",
    }])

    _heading(doc, "Review and Sign-off", 1)
    _grid_table(doc, [
        {"Role": "Client Representative", "Name": project.ClientName, "Signature": "", "Date": ""},
        {"Role": "Product Owner", "Name": project.ProductOwner, "Signature": "", "Date": ""},
        {"Role": "Project Manager", "Name": project.ProjectManager, "Signature": "", "Date": ""},
        {"Role": "Business Analyst", "Name": project.BusinessAnalysts, "Signature": "", "Date": ""},
    ])

    sections = [(k, v) for k, v in content.items() if k != "Document Control"]
    _heading(doc, "Contents", 1)
    for n, (k, v) in enumerate(sections, 1):
        p = doc.add_paragraph()
        run = p.add_run(f"{n}. {k}")
        run.bold = True
        p.paragraph_format.space_after = Pt(1)
        if isinstance(v, dict):
            complex_keys = [sub for sub in v.keys()
                            if not (_is_scalar(v[sub]) or _short_list_inline(v[sub]) is not None)]
            for m, sub in enumerate(complex_keys, 1):
                sp = doc.add_paragraph(f"{n}.{m} {sub}")
                sp.paragraph_format.left_indent = Inches(0.35)
                sp.paragraph_format.space_after = Pt(0)
    doc.add_page_break()

    # ---- document control block
    if control:
        _heading(doc, "Document Control", 1)
        _render_value(doc, control, 2, "")

    # ---- numbered sections
    for n, (key, value) in enumerate(sections, 1):
        _heading(doc, f"{n}. {key}", 1)
        _render_value(doc, value, 2, str(n))

    # ---- appendices (SRD only)
    if doc_type == "SRD":
        letter_code = ord("A")
        appendix = _add_diagram_appendix(doc, project.ProjectID, diagrams, chr(letter_code))
        if appendix:
            letter_code += 1
        _add_uploaded_images(doc, project.ProjectID, chr(letter_code))

    doc.save(file_path)
    return file_path