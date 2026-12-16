# #services_v2.py
# from openai import OpenAI
# from dotenv import load_dotenv
# import os
# import json
# import shutil
# import re

# from docx import Document
# from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_PARAGRAPH_ALIGNMENT
# from docx.shared import Pt, RGBColor, Inches
# from docx.shared import Pt
# from docxcompose.composer import Composer
# import pypandoc

# from PIL import Image
# import requests
# import base64
# import uuid
# from io import BytesIO
# from datetime import date

# from models import db
# from plantuml import PlantUML

# from flask import request

# load_dotenv()
# os.environ["OPENAI_API_KEY"] = os.getenv("OPENAI_API_KEY")


# # Load questions from JSON
# with open("./files/questions_converted.json", "r", encoding="utf-8") as f:
#     questions_data = json.load(f)["questions"]  # Extract the list of questions


# # def openai_response(prompt):
# #     """
# #     Generates content or diagram syntax using an LLM.
# #     """
# #     client = OpenAI()

# #     try:
# #         response = client.chat.completions.create(
# #             model="gpt-4o-mini",
# #             messages=[
# #                 {"role": "system",
# #                  "content": "You are a knowledgeable Business Analyst. Provide detailed insights, functional requirements, and business analysis based on the given prompt."},
# #                 {"role": "user", "content": prompt}],
# #             max_tokens=6000
# #         )
# #         return response.choices[0].message.content or ""
# #     except Exception as e:
# #         print(f"Error generating with LLM: {e}")
# #         raise RuntimeError(f"LLM request failed: {e}") from e

# def openai_json_response(prompt, model="gpt-4o-mini", temperature=0.3, max_tokens=6000):
#     """Always returns valid JSON string. Use for BRD / SRD / analysis."""
#     client = OpenAI()
#     try:
#         response = client.chat.completions.create(
#             model=model,
#             messages=[
#                 {
#                     "role": "system",
#                     "content": (
#                         "You are an expert Business & Systems Analyst. "
#                         "Always respond with pure valid JSON only. "
#                         "Never add markdown, explanations, or extra text."
#                     ),
#                 },
#                 {"role": "user", "content": prompt},
#             ],
#             temperature=temperature,
#             max_tokens=max_tokens,
#             response_format={"type": "json_object"},
#         )
#         return response.choices[0].message.content or ""
#     except Exception as e:
#         print(f"Error generating JSON with LLM: {e}")
#         raise RuntimeError(f"LLM JSON request failed: {e}") from e

# def openai_text_response(prompt, model="gpt-4o-mini", temperature=0.2, max_tokens=4000):
#     """Returns plain text. Use for Mermaid / PlantUML diagram syntax only."""
#     client = OpenAI()
#     try:
#         response = client.chat.completions.create(
#             model=model,
#             messages=[
#                 {
#                     "role": "system",
#                     "content": (
#                         "You are an expert software architect. "
#                         "Return ONLY the diagram syntax requested. "
#                         "No markdown fences, no explanations, no JSON."
#                     ),
#                 },
#                 {"role": "user", "content": prompt},
#             ],
#             temperature=temperature,
#             max_tokens=max_tokens,
#             # NO response_format here – plain text
#         )
#         return response.choices[0].message.content or ""
#     except Exception as e:
#         print(f"Error generating text with LLM: {e}")
#         raise RuntimeError(f"LLM text request failed: {e}") from e


# # Backward compatibility – old name points to JSON version
# def openai_response(prompt, model="gpt-4o-mini", temperature=0.3, max_tokens=6000):
#     return openai_json_response(prompt, model=model, temperature=temperature, max_tokens=max_tokens)

# # def generate_uml_diagram(image_filename, uml_syntax):
# #     plantuml_server = "http://www.plantuml.com/plantuml/png/"
# #     plantuml = PlantUML(url=plantuml_server)

# #     cleaned_output = uml_syntax.strip().replace("```", "").replace("plantuml", "")

# #     try:
# #         image_filename = f"{image_filename}.png"
# #         image_path = os.path.join('static', image_filename)

# #         with open(image_path, "wb") as fh:
# #             fh.write(plantuml.processes(cleaned_output))

# #         # Return the relative URL for the image
# #         return f'/static/{image_filename}'
# #     except:
# #         print("Failed to generate image:")
# #         return None


# # def format_mermaid_syntax(output):
# #     cleaned_output = output.strip().replace("```", "")
# #     mermaid_match = re.search(r"(graph TD|graph LR|sequenceDiagram|classDiagram|stateDiagram-v2|flowchart TD).*", cleaned_output, re.DOTALL)

# #     if not mermaid_match:
# #         return "No valid Mermaid syntax found in the output."

# #     mermaid_syntax = mermaid_match.group(0).strip()
# #     mermaid_syntax = "\n".join([line.strip() for line in mermaid_syntax.splitlines() if line.strip()])
# #     return mermaid_syntax


# # def generate_mermaid_diagram(image_filename, mermaid_syntax):
# #     try:
# #         encoded_syntax = base64.urlsafe_b64encode(mermaid_syntax.encode("utf-8")).decode("utf-8")
# #         url = f"https://mermaid.ink/img/{encoded_syntax}"
# #         response = requests.get(url)

# #         if response.status_code == 200:
# #             image_filename = f"{image_filename}.png"
# #             image_path = os.path.join('static', image_filename)

# #             # Ensure the 'static' directory exists
# #             if not os.path.exists('static'):
# #                 os.makedirs('static')

# #             with open(image_path, "wb") as file:
# #                 file.write(response.content)

# #             print(f"Mermaid diagram saved: {image_path}")  # Debugging
# #             return f'/static/{image_filename}'
# #         else:
# #             print(f"Failed to generate Mermaid diagram: {response.status_code}, {response.text}")
# #             return None
# #     except Exception as e:
# #         print(f"Error generating Mermaid diagram: {e}")
# #         return None

# def _ensure_static_dir():
#     static_dir = os.path.join(os.getcwd(), "static")
#     os.makedirs(static_dir, exist_ok=True)
#     return static_dir


# def _safe_filename(name: str) -> str:
#     """Remove spaces/special chars from filename."""
#     name = re.sub(r'[^\w\-]+', '_', name.strip())
#     return name[:80] or "diagram"


# def format_mermaid_syntax(output: str) -> str:
#     if not output:
#         return ""
#     cleaned = output.strip()
#     # Remove markdown fences
#     cleaned = re.sub(r'^```(?:mermaid)?\s*', '', cleaned, flags=re.IGNORECASE)
#     cleaned = re.sub(r'\s*```$', '', cleaned)
#     cleaned = cleaned.strip()

#     # Try to find a valid mermaid block
#     match = re.search(
#         r'((?:graph|flowchart|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|journey|gantt|pie|mindmap)\s*[\s\S]+)',
#         cleaned,
#         re.IGNORECASE
#     )
#     if match:
#         cleaned = match.group(1).strip()

#     # Normalize line by line
#     lines = [line.rstrip() for line in cleaned.splitlines() if line.strip()]
#     return "\n".join(lines)


# def generate_mermaid_diagram(image_filename: str, mermaid_syntax: str):
#     """
#     Generate Mermaid PNG and save under static/.
#     Returns relative path like /static/xxx.png or None.
#     """
#     try:
#         syntax = format_mermaid_syntax(mermaid_syntax)
#         if not syntax:
#             print("Mermaid: empty syntax after cleaning")
#             return None

#         # Prefer kroki (more reliable than mermaid.ink raw base64)
#         try:
#             resp = requests.post(
#                 "https://kroki.io/mermaid/png",
#                 data=syntax.encode("utf-8"),
#                 headers={"Content-Type": "text/plain"},
#                 timeout=30
#             )
#             if resp.status_code == 200 and resp.content:
#                 static_dir = _ensure_static_dir()
#                 fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
#                 image_path = os.path.join(static_dir, fname)
#                 with open(image_path, "wb") as f:
#                     f.write(resp.content)
#                 print(f"Mermaid diagram saved: {image_path}")
#                 return f"/static/{fname}"
#         except Exception as e:
#             print(f"Kroki mermaid failed, falling back to mermaid.ink: {e}")

#         # Fallback: mermaid.ink
#         encoded = base64.urlsafe_b64encode(syntax.encode("utf-8")).decode("utf-8")
#         url = f"https://mermaid.ink/img/{encoded}"
#         response = requests.get(url, timeout=30)
#         if response.status_code == 200 and response.content:
#             static_dir = _ensure_static_dir()
#             fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
#             image_path = os.path.join(static_dir, fname)
#             with open(image_path, "wb") as f:
#                 f.write(response.content)
#             print(f"Mermaid diagram saved (ink): {image_path}")
#             return f"/static/{fname}"

#         print(f"Mermaid generation failed: {response.status_code}")
#         return None
#     except Exception as e:
#         print(f"Error generating Mermaid diagram: {e}")
#         return None


# def generate_uml_diagram(image_filename: str, uml_syntax: str):
#     """
#     Generate PlantUML PNG and save under static/.
#     Returns relative path like /static/xxx.png or None.
#     """
#     try:
#         if not uml_syntax:
#             return None

#         cleaned = uml_syntax.strip()
#         cleaned = re.sub(r'^```(?:plantuml)?\s*', '', cleaned, flags=re.IGNORECASE)
#         cleaned = re.sub(r'\s*```$', '', cleaned)
#         cleaned = cleaned.strip()

#         # Ensure @startuml / @enduml
#         if not cleaned.lower().startswith("@startuml"):
#             cleaned = "@startuml\n" + cleaned
#         if not cleaned.lower().endswith("@enduml"):
#             cleaned = cleaned + "\n@enduml"

#         plantuml = PlantUML(url="http://www.plantuml.com/plantuml/png/")
#         static_dir = _ensure_static_dir()
#         fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
#         image_path = os.path.join(static_dir, fname)

#         with open(image_path, "wb") as fh:
#             fh.write(plantuml.processes(cleaned))

#         print(f"PlantUML diagram saved: {image_path}")
#         return f"/static/{fname}"
#     except Exception as e:
#         print(f"Error generating PlantUML diagram: {e}")
#         return None

# # def generate_uml_diagram(image_filename, uml_syntax):
# #     plantuml_server = "http://www.plantuml.com/plantuml/png/"
# #     plantuml = PlantUML(url=plantuml_server)

# #     try:
# #         image_filename = f"{image_filename}.png"
# #         image_path = os.path.join('static', image_filename)

# #         # Ensure the 'static' directory exists
# #         if not os.path.exists('static'):
# #             os.makedirs('static')

# #         with open(image_path, "wb") as fh:
# #             fh.write(plantuml.processes(uml_syntax))

# #         print(f"PlantUML diagram saved: {image_path}")  # Debugging
# #         return f'/static/{image_filename}'
# #     except Exception as e:
# #         print(f"Error generating PlantUML diagram: {e}")
# #         return None


# def generate_uml_diagram(image_filename, uml_syntax):
#     plantuml_server = "http://www.plantuml.com/plantuml/png/"
#     plantuml = PlantUML(url=plantuml_server)

#     try:
#         image_filename = f"{image_filename}.png"
#         image_path = os.path.join('static', image_filename)

#         with open(image_path, "wb") as fh:
#             fh.write(plantuml.processes(uml_syntax))

#         return f'/static/{image_filename}'
#     except Exception as e:
#         print(f"Error generating PlantUML diagram: {e}")
#         return None
    
# def create_word_file_diagram(file_path, diagram_type, title, content, project_title=None, custom_first_page_image=None):
#     # Create a Word document
#     document = Document()

#     if custom_first_page_image:
#         document.add_picture(custom_first_page_image, width=Pt(200))  # Adjust size as needed
#         image_paragraph = document.paragraphs[0]
#         image_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

#     # Add title with Calibri font, size 46
#     cover_page_paragraph = document.add_paragraph()
#     cover_run = cover_page_paragraph.add_run(f"Architecuture Diagrams - {project_title} Application")
#     cover_run.font.name = 'Calibri'
#     cover_run.font.color.rgb = RGBColor(121, 19, 118)  # Purple color
#     cover_run.font.size = Pt(46)
#     cover_run.font.bold = True
#     cover_page_paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT

#     # Second Page: Version Information
#     document.add_page_break()

#     document.add_heading(title, level=1)
#     try:
#         # Convert relative URL to absolute URL
#         if file_path.split('\\')[-1] ==  "Mermaid Diagram":
#             absolute_url = request.host_url.rstrip('/') + generate_mermaid_diagram(diagram_type, content)  # Ensures no trailing slash duplication
#         else:
#             absolute_url = request.host_url.rstrip('/') + generate_uml_diagram(diagram_type, content)
#         # Download and insert the Mermaid image
#         response = requests.get(absolute_url)
#         if response.status_code == 200:
#             image_stream = BytesIO(response.content)
#             document.add_picture(image_stream, width=Inches(6))  # Adjust width as needed
#         else:
#             document.add_paragraph("Failed to load diagram image.")
#     except Exception as e:
#         print(f"Diagrams File Creation: Failed to add a diagram due to {e}")
#     document.save(file_path)


# def create_word_file(file_path, title, content, project_title=None, custom_logo_path=None,
#                      custom_image_path=None, custom_first_page_image=None, diagrams=None, project_id=None):
#     """
#     Create a Word document with specific formatting (cover page, TOC, headers/footers, etc.)
#     and custom content. In this version:
#       - Headings remain purple (#791376).
#       - Text wrapped in ** (including bullet points) is bolded in black.
#       - Normal bullet text is also black.
#     """
#     from datetime import date
#     from docx import Document
#     from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_PARAGRAPH_ALIGNMENT
#     from docx.shared import Pt, RGBColor, Inches
#     from docxcompose.composer import Composer
#     import os, shutil, re, requests
#     from io import BytesIO
#     from PIL import Image
#     from flask import request

#     # --- Helper Functions for Diagram Validation ---
#     def is_valid_mermaid_syntax(syntax):
#         return syntax.strip().startswith(("graph TD", "graph LR", "sequenceDiagram", "classDiagram"))

#     def is_valid_plantuml_syntax(syntax):
#         return syntax.strip().startswith("@startuml") and syntax.strip().endswith("@enduml")

#     # --- Pre-process content to fix epic formatting bug ---
#     md_pattern = re.compile(r'(##\s+Epic[^\n]*)(?=###)', re.IGNORECASE | re.MULTILINE)
#     content = md_pattern.sub(r'\1\n', content)

#     plain_pattern = re.compile(r'(Epic\s*\d+:[\s\S]*?)-\s*\*?User\s*Story', re.IGNORECASE | re.MULTILINE | re.DOTALL)
#     content = plain_pattern.sub(r'\1\nUser Story', content)

#     markdown_epic_pattern = re.compile(
#         r'(\*\*Epic\s*\d+:[^*]+\*\*)(\s*-\s*\*\*User\s*Story)',
#         re.IGNORECASE | re.MULTILINE | re.DOTALL
#     )
#     content = markdown_epic_pattern.sub(r'\1\n\2', content)

#     # --- Helper Functions for Manual Markdown Conversion ---
#     def add_markdown_runs(paragraph, text):
#         """
#         Splits the text on occurrences of **...** and adds runs to the paragraph.
#         Text between ** markers is set to bold. All runs here are set to black text.
#         """
#         parts = re.split(r'(\*\*.*?\*\*)', text)
#         for part in parts:
#             if part.startswith("**") and part.endswith("**"):
#                 run = paragraph.add_run(part[2:-2])  # remove ** from both ends
#                 run.bold = True
#             else:
#                 run = paragraph.add_run(part)
#             # Ensure non-heading text is black
#             run.font.color.rgb = RGBColor(0, 0, 0)

#     def process_markdown_content(doc, markdown_text):
#         """
#         Processes markdown text line by line.
#         Recognizes:
#           1) HTML <h2> tags -> Word heading (level 2, purple).
#           2) Lines starting with '#' -> heading, purple color.
#           3) Lines starting with '- ' -> bullet list, black text.
#           4) Everything else -> paragraph, black text.
#         Text wrapped in ** is made bold & black in add_markdown_runs.
#         """
#         for line in markdown_text.splitlines():
#             line = line.strip()
#             if not line:
#                 doc.add_paragraph("")
#                 continue

#             # 1) Check for HTML <h2> tags
#             if line.startswith("<h2") and line.endswith("</h2>"):
#                 # Extract the inner text of the <h2> tag
#                 m = re.search(r"<h2[^>]*>(.*?)</h2>", line)
#                 if m:
#                     heading_text = m.group(1).strip()
#                     heading = doc.add_heading(heading_text, level=2)
#                     # Style the heading: purple color, bold, Calibri, size 14
#                     for run in heading.runs:
#                         run.font.name = "Calibri"
#                         run.font.bold = True
#                         run.font.color.rgb = RGBColor(121, 19, 118)  # #791376
#                         run.font.size = Pt(14)
#                     continue

#             # 2) Regular markdown heading: lines starting with '#' characters
#             if line.startswith("#"):
#                 level = len(line) - len(line.lstrip('#'))
#                 heading_text = line.lstrip('#').strip()
#                 heading = doc.add_heading(heading_text, level=min(level, 6))
#                 for run in heading.runs:
#                     run.font.name = "Calibri"
#                     run.font.color.rgb = RGBColor(121, 19, 118)  # #791376
#                 continue

#             # 3) Bullet points: lines starting with '- '
#             elif line.startswith("- "):
#                 p = doc.add_paragraph(style="List Bullet")
#                 add_markdown_runs(p, line[2:].strip())

#             # 4) Plain paragraph
#             else:
#                 p = doc.add_paragraph()
#                 add_markdown_runs(p, line)

#     # --- Build the Base Document ---
#     created_date = str(date.today())
#     base_doc = Document()

#     # Cover Page
#     if custom_first_page_image:
#         base_doc.add_picture(custom_first_page_image, width=Pt(200))
#         pic_para = base_doc.paragraphs[-1]
#         pic_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

#     cover_para = base_doc.add_paragraph()
#     cover_run = cover_para.add_run(f"Software Requirements Specification - {project_title} Application")
#     cover_run.font.name = 'Calibri'
#     cover_run.font.color.rgb = RGBColor(121, 19, 118)  # #791376
#     cover_run.font.size = Pt(46)
#     cover_run.font.bold = True
#     cover_para.alignment = WD_ALIGN_PARAGRAPH.LEFT

#     base_doc.add_page_break()

#     # Second Page: Version Information & Custom Image
#     if custom_image_path:
#         base_doc.add_picture(custom_image_path, width=Pt(300))
#         img_para = base_doc.paragraphs[-1]
#         img_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

#     version_para = base_doc.add_paragraph("Version <>")
#     version_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
#     version_para.runs[0].font.name = "Calibri"
#     version_para.runs[0].font.size = Pt(14)

#     table = base_doc.add_table(rows=2, cols=4)
#     table.style = 'Table Grid'
#     headers = ['Version', 'Date', 'Author', 'Reason for changes']
#     row = table.rows[0]
#     for idx, header in enumerate(headers):
#         cell = row.cells[idx]
#         cell.text = header
#         cell.paragraphs[0].runs[0].font.bold = True
#         cell.paragraphs[0].runs[0].font.name = "Calibri"
#         cell.paragraphs[0].runs[0].font.color.rgb = RGBColor(121, 19, 118)  # #791376

#     table.rows[1].cells[0].text = "Initial"
#     table.rows[1].cells[1].text = created_date
#     table.rows[1].cells[2].text = "AI"
#     table.rows[1].cells[3].text = "Initial SRS"

#     # Footer Setup
#     for section in base_doc.sections:
#         footer = section.footer
#         footer_para = footer.paragraphs[0]
#         footer_para.text = "Suite 600 – 170 University Ave, Toronto, Ontario, Canada M5V 2H8"
#         footer_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
#         if custom_logo_path:
#             run = footer_para.add_run()
#             run.add_picture(custom_logo_path, width=Pt(50))
#             footer_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
#         footer_run = footer_para.add_run("\nwww.247labs.com")
#         footer_run.font.color.rgb = RGBColor(121, 19, 118)  # #791376
#         footer_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

#     base_doc.add_page_break()

#     # Table of Contents
#     toc_heading = base_doc.add_paragraph("Table of Contents")
#     toc_heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
#     toc_heading_run = toc_heading.runs[0]
#     toc_heading_run.font.name = "Calibri"
#     toc_heading_run.font.size = Pt(16)
#     toc_heading_run.font.color.rgb = RGBColor(121, 19, 118)  # #791376
#     toc_heading_run.font.bold = True

#     toc_content = [
#         ("1. Introduction", 0),
#         ("1.1 Document Purpose", 1),
#         ("1.2 Vision", 1),
#         ("1.3 About the Client", 1),
#         ("1.4 Terms and Definitions", 1),
#         ("2. Solution Summary", 0),
#         ("3. Users Definition", 0),
#         ("4. Scope of the Project", 0),
#         ("4.1 In-Scope", 1),
#         ("4.2 Out-of-Scope", 1),
#         ("5. Functional Requirements", 0),
#         ("5.1 Epic and User Stories", 1),
#         ("5.2 Acceptance Criteria", 1),
#         ("6. Non-Functional Requirements (NFRs)", 0),
#         ("7. Technology Architecture", 0),
#         ("7.1 ERD", 1),
#         ("7.2 External Interface Requirements", 1),
#         ("8. Admin and Super Admin Features", 0),
#         ("9. System Features", 0),
#         ("10. Technical Requirements", 0),
#         ("11. Application Design - blank for all screenshots", 0)
#     ]
#     for item, level in toc_content:
#         para = base_doc.add_paragraph(item)
#         run = para.runs[0]
#         run.font.name = "Calibri"
#         run.font.size = Pt(14 if level == 0 else 12)
#         run.font.bold = (level == 0)
#         # We keep TOC text black
#         run.font.color.rgb = RGBColor(0, 0, 0)
#         para.paragraph_format.left_indent = Pt(level * 20)

#     base_doc.add_page_break()

#     # Save the base document to a temporary file
#     base_docx_file = "base_docx.docx"
#     base_doc.save(base_docx_file)

#     # --- Convert Markdown Content Manually ---
#     additional_doc = Document()
#     process_markdown_content(additional_doc, content)

#     # Process diagrams (if any)
#     # if diagrams:
#     #     print("Starting diagram generation and insertion...")  # Debugging
#     #     for diagram in diagrams:
#     #         print(f"Processing diagram: {diagram}")  # Debugging
#     #         diagram_type = diagram.get("DiagramType")
#     #         diagram_data = diagram.get("DiagramData")

#     #         # Clean the diagram data
#     #         if diagram_data:
#     #             diagram_data = diagram_data.strip().replace("```", "").replace("plantuml", "").replace("mermaid", "")

#     #         print(f"Diagram Type: {diagram_type}, Diagram Data: {diagram_data}")  # Debugging

#     #         if diagram_type == "Mermaid Diagram" and is_valid_mermaid_syntax(diagram_data):
#     #             print("Generating Mermaid diagram...")  # Debugging
#     #             diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
#     #         elif diagram_type in ["System Diagram", "ERD"] and is_valid_plantuml_syntax(diagram_data):
#     #             print("Generating PlantUML diagram...")  # Debugging
#     #             diagram_url = generate_uml_diagram(diagram_type, diagram_data)
#     #         else:
#     #             print(f"Invalid syntax for diagram type: {diagram_type}")  # Debugging
#     #             continue

#     #         if diagram_url is None:
#     #             print(f"Failed to generate diagram: {diagram_type}")  # Debugging
#     #             continue

#     #         print(f"Generated Diagram URL: {diagram_url}")  # Debugging

#     #         # Insert the diagram into the document
#     #         try:
#     #             image_path = os.path.join(os.getcwd(), diagram_url.lstrip('/'))
#     #             if os.path.exists(image_path):
#     #                 print(f"Image found: {image_path}")  # Debugging
#     #                 additional_doc.add_paragraph(diagram_type)  # Add a title for the diagram
#     #                 additional_doc.add_picture(image_path, width=Inches(6))  # Adjust width as needed
#     #             else:
#     #                 print(f"Image not found: {image_path}")  # Debugging
#     #                 additional_doc.add_paragraph(f"Failed to load diagram: {diagram_type}")
#     #         except Exception as e:
#     #             print(f"Failed to insert diagram: {e}")  # Debugging
#     #             additional_doc.add_paragraph(f"Failed to insert diagram: {diagram_type}")
#         # ---------- Process diagrams (FIXED) ----------
#     if diagrams:
#         print("Starting diagram generation and insertion...")
#         additional_doc.add_page_break()
#         additional_doc.add_heading("System Architecture Diagrams", level=1)

#         for diagram in diagrams:
#             diagram_type = (diagram.get("DiagramType") or "").strip()
#             diagram_data = diagram.get("DiagramData") or ""

#             print(f"Processing diagram: {diagram_type}")

#             if not diagram_data.strip():
#                 additional_doc.add_paragraph(f"{diagram_type}: No diagram data available.")
#                 continue

#             diagram_url = None

#             # Decide type more safely
#             lower_type = diagram_type.lower()
#             is_mermaid = "mermaid" in lower_type
#             is_plantuml = any(x in lower_type for x in ["system", "erd", "plantuml", "uml"])

#             if is_mermaid:
#                 diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
#             elif is_plantuml:
#                 diagram_url = generate_uml_diagram(diagram_type, diagram_data)
#             else:
#                 # Try both as fallback
#                 diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
#                 if not diagram_url:
#                     diagram_url = generate_uml_diagram(diagram_type, diagram_data)

#             if not diagram_url:
#                 print(f"Failed to generate diagram: {diagram_type}")
#                 additional_doc.add_paragraph(f"Failed to generate diagram: {diagram_type}")
#                 continue

#             # Resolve local file path robustly
#             # diagram_url is like "/static/xxx.png"
#             relative = diagram_url.lstrip("/").replace("\\", "/")
#             image_path = os.path.join(os.getcwd(), *relative.split("/"))

#             print(f"Looking for image at: {image_path}")

#             if not os.path.isfile(image_path):
#                 print(f"Image not found: {image_path}")
#                 additional_doc.add_paragraph(f"Failed to load diagram image: {diagram_type}")
#                 continue

#             try:
#                 # Title
#                 p = additional_doc.add_paragraph()
#                 run = p.add_run(diagram_type)
#                 run.bold = True
#                 run.font.size = Pt(14)

#                 # Embed image
#                 additional_doc.add_picture(image_path, width=Inches(6.0))
#                 last_para = additional_doc.paragraphs[-1]
#                 last_para.alignment = WD_ALIGN_PARAGRAPH.CENTER

#                 additional_doc.add_paragraph("")  # spacing
#                 print(f"Successfully embedded: {diagram_type}")
#             except Exception as e:
#                 print(f"Failed to insert diagram {diagram_type}: {e}")
#                 additional_doc.add_paragraph(f"Failed to insert diagram: {diagram_type} ({e})")

#     # Process uploaded images from project-specific folder
#     image_extensions = ('.png', '.jpg', '.jpeg', '.bmp', '.gif')
#     if project_id is not None:
#         project_upload_dir = os.path.join(os.getcwd(), 'uploads', str(project_id))
#         if os.path.exists(project_upload_dir):
#             images = [f for f in os.listdir(project_upload_dir) if f.lower().endswith(image_extensions)]
#             for img in images:
#                 img_path = os.path.join(project_upload_dir, img)
#                 try:
#                     with Image.open(img_path) as image:
#                         aspect_ratio = image.height / image.width
#                     para = additional_doc.add_paragraph()
#                     run = para.add_run()
#                     run.add_picture(img_path, width=Inches(6), height=Inches(6 * aspect_ratio))
#                     para.alignment = WD_ALIGN_PARAGRAPH.CENTER
#                 except Exception as e:
#                     print(f"Error adding image {img}: {e}")
#             shutil.rmtree(project_upload_dir, ignore_errors=True)

#     # --- Merge the Converted Content with the Base Document ---
#     additional_docx_file = "temp_docx.docx"
#     additional_doc.save(additional_docx_file)
#     base_doc = Document(base_docx_file)
#     composer = Composer(base_doc)
#     add_doc = Document(additional_docx_file)
#     composer.append(add_doc)
#     composer.save(file_path)

#     # Clean up temporary files
#     try:
#         os.remove(base_docx_file)
#         os.remove(additional_docx_file)
#     except Exception as cleanup_err:
#         print(f"Cleanup error: {cleanup_err}")

#services_v2.py
from openai import OpenAI
from dotenv import load_dotenv
import os
import json
import shutil
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_PARAGRAPH_ALIGNMENT
from docx.shared import Pt, RGBColor, Inches
from docx.shared import Pt
from docxcompose.composer import Composer
import pypandoc

from PIL import Image
import requests
import base64
import uuid
from io import BytesIO
from datetime import date

from models import db
from plantuml import PlantUML

from flask import request

load_dotenv()
os.environ["OPENAI_API_KEY"] = os.getenv("OPENAI_API_KEY")


# Load questions from JSON
with open("./files/questions_converted.json", "r", encoding="utf-8") as f:
    questions_data = json.load(f)["questions"]  # Extract the list of questions


# def openai_response(prompt):
#     """
#     Generates content or diagram syntax using an LLM.
#     """
#     client = OpenAI()

#     try:
#         response = client.chat.completions.create(
#             model="gpt-4o-mini",
#             messages=[
#                 {"role": "system",
#                  "content": "You are a knowledgeable Business Analyst. Provide detailed insights, functional requirements, and business analysis based on the given prompt."},
#                 {"role": "user", "content": prompt}],
#             max_tokens=6000
#         )
#         return response.choices[0].message.content or ""
#     except Exception as e:
#         print(f"Error generating with LLM: {e}")
#         raise RuntimeError(f"LLM request failed: {e}") from e

def openai_json_response(prompt, model="gpt-4o-mini", temperature=0.3, max_tokens=6000):
    """Always returns valid JSON string. Use for BRD / SRD / analysis."""
    client = OpenAI()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert Business & Systems Analyst. "
                        "Always respond with pure valid JSON only. "
                        "Never add markdown, explanations, or extra text."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""
    except Exception as e:
        print(f"Error generating JSON with LLM: {e}")
        raise RuntimeError(f"LLM JSON request failed: {e}") from e

def openai_text_response(prompt, model="gpt-4o-mini", temperature=0.2, max_tokens=4000):
    """Returns plain text. Use for Mermaid / PlantUML diagram syntax only."""
    client = OpenAI()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert software architect. "
                        "Return ONLY the diagram syntax requested. "
                        "No markdown fences, no explanations, no JSON."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            # NO response_format here – plain text
        )
        return response.choices[0].message.content or ""
    except Exception as e:
        print(f"Error generating text with LLM: {e}")
        raise RuntimeError(f"LLM text request failed: {e}") from e


# Backward compatibility – old name points to JSON version
def openai_response(prompt, model="gpt-4o-mini", temperature=0.3, max_tokens=6000):
    return openai_json_response(prompt, model=model, temperature=temperature, max_tokens=max_tokens)

# def generate_uml_diagram(image_filename, uml_syntax):
#     plantuml_server = "http://www.plantuml.com/plantuml/png/"
#     plantuml = PlantUML(url=plantuml_server)

#     cleaned_output = uml_syntax.strip().replace("```", "").replace("plantuml", "")

#     try:
#         image_filename = f"{image_filename}.png"
#         image_path = os.path.join('static', image_filename)

#         with open(image_path, "wb") as fh:
#             fh.write(plantuml.processes(cleaned_output))

#         # Return the relative URL for the image
#         return f'/static/{image_filename}'
#     except:
#         print("Failed to generate image:")
#         return None


# def format_mermaid_syntax(output):
#     cleaned_output = output.strip().replace("```", "")
#     mermaid_match = re.search(r"(graph TD|graph LR|sequenceDiagram|classDiagram|stateDiagram-v2|flowchart TD).*", cleaned_output, re.DOTALL)

#     if not mermaid_match:
#         return "No valid Mermaid syntax found in the output."

#     mermaid_syntax = mermaid_match.group(0).strip()
#     mermaid_syntax = "\n".join([line.strip() for line in mermaid_syntax.splitlines() if line.strip()])
#     return mermaid_syntax


# def generate_mermaid_diagram(image_filename, mermaid_syntax):
#     try:
#         encoded_syntax = base64.urlsafe_b64encode(mermaid_syntax.encode("utf-8")).decode("utf-8")
#         url = f"https://mermaid.ink/img/{encoded_syntax}"
#         response = requests.get(url)

#         if response.status_code == 200:
#             image_filename = f"{image_filename}.png"
#             image_path = os.path.join('static', image_filename)

#             # Ensure the 'static' directory exists
#             if not os.path.exists('static'):
#                 os.makedirs('static')

#             with open(image_path, "wb") as file:
#                 file.write(response.content)

#             print(f"Mermaid diagram saved: {image_path}")  # Debugging
#             return f'/static/{image_filename}'
#         else:
#             print(f"Failed to generate Mermaid diagram: {response.status_code}, {response.text}")
#             return None
#     except Exception as e:
#         print(f"Error generating Mermaid diagram: {e}")
#         return None

def _ensure_static_dir():
    static_dir = os.path.join(os.getcwd(), "static")
    os.makedirs(static_dir, exist_ok=True)
    return static_dir


def _safe_filename(name: str) -> str:
    """Remove spaces/special chars from filename."""
    name = re.sub(r'[^\w\-]+', '_', name.strip())
    return name[:80] or "diagram"


def format_mermaid_syntax(output: str) -> str:
    if not output:
        return ""
    cleaned = output.strip()
    # Remove markdown fences
    cleaned = re.sub(r'^```(?:mermaid)?\s*', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s*```$', '', cleaned)
    cleaned = cleaned.strip()

    # Try to find a valid mermaid block
    match = re.search(
        r'((?:graph|flowchart|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|journey|gantt|pie|mindmap)\s*[\s\S]+)',
        cleaned,
        re.IGNORECASE
    )
    if match:
        cleaned = match.group(1).strip()

    # Normalize line by line
    lines = [line.rstrip() for line in cleaned.splitlines() if line.strip()]
    return "\n".join(lines)


def generate_mermaid_diagram(image_filename: str, mermaid_syntax: str):
    """
    Generate Mermaid PNG and save under static/.
    Returns relative path like /static/xxx.png or None.
    """
    try:
        syntax = format_mermaid_syntax(mermaid_syntax)
        if not syntax:
            print("Mermaid: empty syntax after cleaning")
            return None

        # Prefer kroki (more reliable than mermaid.ink raw base64)
        try:
            resp = requests.post(
                "https://kroki.io/mermaid/png",
                data=syntax.encode("utf-8"),
                headers={"Content-Type": "text/plain"},
                timeout=30
            )
            if resp.status_code == 200 and resp.content:
                static_dir = _ensure_static_dir()
                fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
                image_path = os.path.join(static_dir, fname)
                with open(image_path, "wb") as f:
                    f.write(resp.content)
                print(f"Mermaid diagram saved: {image_path}")
                return f"/static/{fname}"
        except Exception as e:
            print(f"Kroki mermaid failed, falling back to mermaid.ink: {e}")

        # Fallback: mermaid.ink
        encoded = base64.urlsafe_b64encode(syntax.encode("utf-8")).decode("utf-8")
        url = f"https://mermaid.ink/img/{encoded}"
        response = requests.get(url, timeout=30)
        if response.status_code == 200 and response.content:
            static_dir = _ensure_static_dir()
            fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
            image_path = os.path.join(static_dir, fname)
            with open(image_path, "wb") as f:
                f.write(response.content)
            print(f"Mermaid diagram saved (ink): {image_path}")
            return f"/static/{fname}"

        print(f"Mermaid generation failed: {response.status_code}")
        return None
    except Exception as e:
        print(f"Error generating Mermaid diagram: {e}")
        return None


def generate_uml_diagram(image_filename: str, uml_syntax: str):
    """
    Generate PlantUML PNG and save under static/.
    Returns relative path like /static/xxx.png or None.
    """
    try:
        if not uml_syntax:
            return None

        cleaned = uml_syntax.strip()
        cleaned = re.sub(r'^```(?:plantuml)?\s*', '', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'\s*```$', '', cleaned)
        cleaned = cleaned.strip()

        # Ensure @startuml / @enduml
        if not cleaned.lower().startswith("@startuml"):
            cleaned = "@startuml\n" + cleaned
        if not cleaned.lower().endswith("@enduml"):
            cleaned = cleaned + "\n@enduml"

        plantuml = PlantUML(url="http://www.plantuml.com/plantuml/png/")
        static_dir = _ensure_static_dir()
        fname = f"{_safe_filename(image_filename)}_{uuid.uuid4().hex[:8]}.png"
        image_path = os.path.join(static_dir, fname)

        with open(image_path, "wb") as fh:
            fh.write(plantuml.processes(cleaned))

        print(f"PlantUML diagram saved: {image_path}")
        return f"/static/{fname}"
    except Exception as e:
        print(f"Error generating PlantUML diagram: {e}")
        return None

def generate_uml_diagram(image_filename, uml_syntax):
    plantuml_server = "http://www.plantuml.com/plantuml/png/"
    plantuml = PlantUML(url=plantuml_server)

    try:
        image_filename = f"{image_filename}.png"
        image_path = os.path.join('static', image_filename)

        # Ensure the 'static' directory exists
        if not os.path.exists('static'):
            os.makedirs('static')

        with open(image_path, "wb") as fh:
            fh.write(plantuml.processes(uml_syntax))

        print(f"PlantUML diagram saved: {image_path}")  # Debugging
        return f'/static/{image_filename}'
    except Exception as e:
        print(f"Error generating PlantUML diagram: {e}")
        return None


def generate_uml_diagram(image_filename, uml_syntax):
    plantuml_server = "http://www.plantuml.com/plantuml/png/"
    plantuml = PlantUML(url=plantuml_server)

    try:
        image_filename = f"{image_filename}.png"
        image_path = os.path.join('static', image_filename)

        with open(image_path, "wb") as fh:
            fh.write(plantuml.processes(uml_syntax))

        return f'/static/{image_filename}'
    except Exception as e:
        print(f"Error generating PlantUML diagram: {e}")
        return None
    
def create_word_file_diagram(file_path, diagram_type, title, content, project_title=None, custom_first_page_image=None):
    # Create a Word document
    document = Document()

    if custom_first_page_image:
        document.add_picture(custom_first_page_image, width=Pt(200))  # Adjust size as needed
        image_paragraph = document.paragraphs[0]
        image_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    # Add title with Calibri font, size 46
    cover_page_paragraph = document.add_paragraph()
    cover_run = cover_page_paragraph.add_run(f"Architecuture Diagrams - {project_title} Application")
    cover_run.font.name = 'Calibri'
    cover_run.font.color.rgb = RGBColor(0, 80, 81)  # Dark teal (#005051)
    cover_run.font.size = Pt(46)
    cover_run.font.bold = True
    cover_page_paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT

    # Second Page: Version Information
    document.add_page_break()

    document.add_heading(title, level=1)
    try:
        # Convert relative URL to absolute URL
        if file_path.split('\\')[-1] ==  "Mermaid Diagram":
            absolute_url = request.host_url.rstrip('/') + generate_mermaid_diagram(diagram_type, content)  # Ensures no trailing slash duplication
        else:
            absolute_url = request.host_url.rstrip('/') + generate_uml_diagram(diagram_type, content)
        # Download and insert the Mermaid image
        response = requests.get(absolute_url)
        if response.status_code == 200:
            image_stream = BytesIO(response.content)
            document.add_picture(image_stream, width=Inches(6))  # Adjust width as needed
        else:
            document.add_paragraph("Failed to load diagram image.")
    except Exception as e:
        print(f"Diagrams File Creation: Failed to add a diagram due to {e}")
    document.save(file_path)


def create_word_file(file_path, title, content, project_title=None, custom_logo_path=None,
                     custom_image_path=None, custom_first_page_image=None, diagrams=None, project_id=None):
    """
    Create a Word document with specific formatting (cover page, TOC, headers/footers, etc.)
    and custom content. In this version:
      - Headings remain dark teal (#005051).
      - Text wrapped in ** (including bullet points) is bolded in black.
      - Normal bullet text is also black.
    """
    from datetime import date
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_PARAGRAPH_ALIGNMENT
    from docx.shared import Pt, RGBColor, Inches
    from docxcompose.composer import Composer
    import os, shutil, re, requests
    from io import BytesIO
    from PIL import Image
    from flask import request

    # --- Helper Functions for Diagram Validation ---
    def is_valid_mermaid_syntax(syntax):
        return syntax.strip().startswith(("graph TD", "graph LR", "sequenceDiagram", "classDiagram"))

    def is_valid_plantuml_syntax(syntax):
        return syntax.strip().startswith("@startuml") and syntax.strip().endswith("@enduml")

    # --- Pre-process content to fix epic formatting bug ---
    md_pattern = re.compile(r'(##\s+Epic[^\n]*)(?=###)', re.IGNORECASE | re.MULTILINE)
    content = md_pattern.sub(r'\1\n', content)

    plain_pattern = re.compile(r'(Epic\s*\d+:[\s\S]*?)-\s*\*?User\s*Story', re.IGNORECASE | re.MULTILINE | re.DOTALL)
    content = plain_pattern.sub(r'\1\nUser Story', content)

    markdown_epic_pattern = re.compile(
        r'(\*\*Epic\s*\d+:[^*]+\*\*)(\s*-\s*\*\*User\s*Story)',
        re.IGNORECASE | re.MULTILINE | re.DOTALL
    )
    content = markdown_epic_pattern.sub(r'\1\n\2', content)

    # --- Helper Functions for Manual Markdown Conversion ---
    def add_markdown_runs(paragraph, text):
        """
        Splits the text on occurrences of **...** and adds runs to the paragraph.
        Text between ** markers is set to bold. All runs here are set to black text.
        """
        parts = re.split(r'(\*\*.*?\*\*)', text)
        for part in parts:
            if part.startswith("**") and part.endswith("**"):
                run = paragraph.add_run(part[2:-2])  # remove ** from both ends
                run.bold = True
            else:
                run = paragraph.add_run(part)
            # Ensure non-heading text is black
            run.font.color.rgb = RGBColor(0, 0, 0)

    def process_markdown_content(doc, markdown_text):
        """
        Processes markdown text line by line.
        Recognizes:
          1) HTML <h2> tags -> Word heading (level 2, purple).
          2) Lines starting with '#' -> heading, purple color.
          3) Lines starting with '- ' -> bullet list, black text.
          4) Everything else -> paragraph, black text.
        Text wrapped in ** is made bold & black in add_markdown_runs.
        """
        for line in markdown_text.splitlines():
            line = line.strip()
            if not line:
                doc.add_paragraph("")
                continue

            # 1) Check for HTML <h2> tags
            if line.startswith("<h2") and line.endswith("</h2>"):
                # Extract the inner text of the <h2> tag
                m = re.search(r"<h2[^>]*>(.*?)</h2>", line)
                if m:
                    heading_text = m.group(1).strip()
                    heading = doc.add_heading(heading_text, level=2)
                    # Style the heading: purple color, bold, Calibri, size 14
                    for run in heading.runs:
                        run.font.name = "Calibri"
                        run.font.bold = True
                        run.font.color.rgb = RGBColor(0, 80, 81)  # #005051
                        run.font.size = Pt(14)
                    continue

            # 2) Regular markdown heading: lines starting with '#' characters
            if line.startswith("#"):
                level = len(line) - len(line.lstrip('#'))
                heading_text = line.lstrip('#').strip()
                heading = doc.add_heading(heading_text, level=min(level, 6))
                for run in heading.runs:
                    run.font.name = "Calibri"
                    run.font.color.rgb = RGBColor(0, 80, 81)  # #005051
                continue

            # 3) Bullet points: lines starting with '- '
            elif line.startswith("- "):
                p = doc.add_paragraph(style="List Bullet")
                add_markdown_runs(p, line[2:].strip())

            # 4) Plain paragraph
            else:
                p = doc.add_paragraph()
                add_markdown_runs(p, line)

    # --- Build the Base Document ---
    created_date = str(date.today())
    base_doc = Document()

    # Cover Page
    if custom_first_page_image:
        base_doc.add_picture(custom_first_page_image, width=Pt(200))
        pic_para = base_doc.paragraphs[-1]
        pic_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    cover_para = base_doc.add_paragraph()
    cover_run = cover_para.add_run(f"Software Requirements Specification - {project_title} Application")
    cover_run.font.name = 'Calibri'
    cover_run.font.color.rgb = RGBColor(0, 80, 81)  # #005051
    cover_run.font.size = Pt(46)
    cover_run.font.bold = True
    cover_para.alignment = WD_ALIGN_PARAGRAPH.LEFT

    base_doc.add_page_break()

    # Second Page: Version Information & Custom Image
    if custom_image_path:
        base_doc.add_picture(custom_image_path, width=Pt(300))
        img_para = base_doc.paragraphs[-1]
        img_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    version_para = base_doc.add_paragraph("Version <>")
    version_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    version_para.runs[0].font.name = "Calibri"
    version_para.runs[0].font.size = Pt(14)

    table = base_doc.add_table(rows=2, cols=4)
    table.style = 'Table Grid'
    headers = ['Version', 'Date', 'Author', 'Reason for changes']
    row = table.rows[0]
    for idx, header in enumerate(headers):
        cell = row.cells[idx]
        cell.text = header
        cell.paragraphs[0].runs[0].font.bold = True
        cell.paragraphs[0].runs[0].font.name = "Calibri"
        cell.paragraphs[0].runs[0].font.color.rgb = RGBColor(0, 80, 81)  # #005051

    table.rows[1].cells[0].text = "Initial"
    table.rows[1].cells[1].text = created_date
    table.rows[1].cells[2].text = "AI"
    table.rows[1].cells[3].text = "Initial SRS"

    # Footer Setup
    for section in base_doc.sections:
        footer = section.footer
        footer_para = footer.paragraphs[0]
        footer_para.text = "Suite 600 – 170 University Ave, Toronto, Ontario, Canada M5V 2H8"
        footer_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        if custom_logo_path:
            run = footer_para.add_run()
            run.add_picture(custom_logo_path, width=Pt(50))
            footer_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        footer_run = footer_para.add_run("\nwww.247labs.com")
        footer_run.font.color.rgb = RGBColor(0, 80, 81)  # #005051
        footer_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    base_doc.add_page_break()

    # Table of Contents
    toc_heading = base_doc.add_paragraph("Table of Contents")
    toc_heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    toc_heading_run = toc_heading.runs[0]
    toc_heading_run.font.name = "Calibri"
    toc_heading_run.font.size = Pt(16)
    toc_heading_run.font.color.rgb = RGBColor(0, 80, 81)  # #005051
    toc_heading_run.font.bold = True

    toc_content = [
        ("1. Introduction", 0),
        ("1.1 Document Purpose", 1),
        ("1.2 Vision", 1),
        ("1.3 About the Client", 1),
        ("1.4 Terms and Definitions", 1),
        ("2. Solution Summary", 0),
        ("3. Users Definition", 0),
        ("4. Scope of the Project", 0),
        ("4.1 In-Scope", 1),
        ("4.2 Out-of-Scope", 1),
        ("5. Functional Requirements", 0),
        ("5.1 Epic and User Stories", 1),
        ("5.2 Acceptance Criteria", 1),
        ("6. Non-Functional Requirements (NFRs)", 0),
        ("7. Technology Architecture", 0),
        ("7.1 ERD", 1),
        ("7.2 External Interface Requirements", 1),
        ("8. Admin and Super Admin Features", 0),
        ("9. System Features", 0),
        ("10. Technical Requirements", 0),
        ("11. Application Design - blank for all screenshots", 0)
    ]
    for item, level in toc_content:
        para = base_doc.add_paragraph(item)
        run = para.runs[0]
        run.font.name = "Calibri"
        run.font.size = Pt(14 if level == 0 else 12)
        run.font.bold = (level == 0)
        # We keep TOC text black
        run.font.color.rgb = RGBColor(0, 0, 0)
        para.paragraph_format.left_indent = Pt(level * 20)

    base_doc.add_page_break()

    # Save the base document to a temporary file
    base_docx_file = "base_docx.docx"
    base_doc.save(base_docx_file)

    # --- Convert Markdown Content Manually ---
    additional_doc = Document()
    process_markdown_content(additional_doc, content)

    # Process diagrams (if any)
    # if diagrams:
    #     print("Starting diagram generation and insertion...")  # Debugging
    #     for diagram in diagrams:
    #         print(f"Processing diagram: {diagram}")  # Debugging
    #         diagram_type = diagram.get("DiagramType")
    #         diagram_data = diagram.get("DiagramData")

    #         # Clean the diagram data
    #         if diagram_data:
    #             diagram_data = diagram_data.strip().replace("```", "").replace("plantuml", "").replace("mermaid", "")

    #         print(f"Diagram Type: {diagram_type}, Diagram Data: {diagram_data}")  # Debugging

    #         if diagram_type == "Mermaid Diagram" and is_valid_mermaid_syntax(diagram_data):
    #             print("Generating Mermaid diagram...")  # Debugging
    #             diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
    #         elif diagram_type in ["System Diagram", "ERD"] and is_valid_plantuml_syntax(diagram_data):
    #             print("Generating PlantUML diagram...")  # Debugging
    #             diagram_url = generate_uml_diagram(diagram_type, diagram_data)
    #         else:
    #             print(f"Invalid syntax for diagram type: {diagram_type}")  # Debugging
    #             continue

    #         if diagram_url is None:
    #             print(f"Failed to generate diagram: {diagram_type}")  # Debugging
    #             continue

    #         print(f"Generated Diagram URL: {diagram_url}")  # Debugging

    #         # Insert the diagram into the document
    #         try:
    #             image_path = os.path.join(os.getcwd(), diagram_url.lstrip('/'))
    #             if os.path.exists(image_path):
    #                 print(f"Image found: {image_path}")  # Debugging
    #                 additional_doc.add_paragraph(diagram_type)  # Add a title for the diagram
    #                 additional_doc.add_picture(image_path, width=Inches(6))  # Adjust width as needed
    #             else:
    #                 print(f"Image not found: {image_path}")  # Debugging
    #                 additional_doc.add_paragraph(f"Failed to load diagram: {diagram_type}")
    #         except Exception as e:
    #             print(f"Failed to insert diagram: {e}")  # Debugging
    #             additional_doc.add_paragraph(f"Failed to insert diagram: {diagram_type}")
        # ---------- Process diagrams (FIXED) ----------
    if diagrams:
        print("Starting diagram generation and insertion...")
        additional_doc.add_page_break()
        additional_doc.add_heading("System Architecture Diagrams", level=1)

        for diagram in diagrams:
            diagram_type = (diagram.get("DiagramType") or "").strip()
            diagram_data = diagram.get("DiagramData") or ""

            print(f"Processing diagram: {diagram_type}")

            if not diagram_data.strip():
                additional_doc.add_paragraph(f"{diagram_type}: No diagram data available.")
                continue

            diagram_url = None

            # Decide type more safely
            lower_type = diagram_type.lower()
            is_mermaid = "mermaid" in lower_type
            is_plantuml = any(x in lower_type for x in ["system", "erd", "plantuml", "uml"])

            if is_mermaid:
                diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
            elif is_plantuml:
                diagram_url = generate_uml_diagram(diagram_type, diagram_data)
            else:
                # Try both as fallback
                diagram_url = generate_mermaid_diagram(diagram_type, diagram_data)
                if not diagram_url:
                    diagram_url = generate_uml_diagram(diagram_type, diagram_data)

            if not diagram_url:
                print(f"Failed to generate diagram: {diagram_type}")
                additional_doc.add_paragraph(f"Failed to generate diagram: {diagram_type}")
                continue

            # Resolve local file path robustly
            # diagram_url is like "/static/xxx.png"
            relative = diagram_url.lstrip("/").replace("\\", "/")
            image_path = os.path.join(os.getcwd(), *relative.split("/"))

            print(f"Looking for image at: {image_path}")

            if not os.path.isfile(image_path):
                print(f"Image not found: {image_path}")
                additional_doc.add_paragraph(f"Failed to load diagram image: {diagram_type}")
                continue

            try:
                # Title
                p = additional_doc.add_paragraph()
                run = p.add_run(diagram_type)
                run.bold = True
                run.font.size = Pt(14)

                # Embed image
                additional_doc.add_picture(image_path, width=Inches(6.0))
                last_para = additional_doc.paragraphs[-1]
                last_para.alignment = WD_ALIGN_PARAGRAPH.CENTER

                additional_doc.add_paragraph("")  # spacing
                print(f"Successfully embedded: {diagram_type}")
            except Exception as e:
                print(f"Failed to insert diagram {diagram_type}: {e}")
                additional_doc.add_paragraph(f"Failed to insert diagram: {diagram_type} ({e})")

    # Process uploaded images from project-specific folder
    image_extensions = ('.png', '.jpg', '.jpeg', '.bmp', '.gif')
    if project_id is not None:
        project_upload_dir = os.path.join(os.getcwd(), 'uploads', str(project_id))
        if os.path.exists(project_upload_dir):
            images = [f for f in os.listdir(project_upload_dir) if f.lower().endswith(image_extensions)]
            for img in images:
                img_path = os.path.join(project_upload_dir, img)
                try:
                    with Image.open(img_path) as image:
                        aspect_ratio = image.height / image.width
                    para = additional_doc.add_paragraph()
                    run = para.add_run()
                    run.add_picture(img_path, width=Inches(6), height=Inches(6 * aspect_ratio))
                    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                except Exception as e:
                    print(f"Error adding image {img}: {e}")
            shutil.rmtree(project_upload_dir, ignore_errors=True)

    # --- Merge the Converted Content with the Base Document ---
    additional_docx_file = "temp_docx.docx"
    additional_doc.save(additional_docx_file)
    base_doc = Document(base_docx_file)
    composer = Composer(base_doc)
    add_doc = Document(additional_docx_file)
    composer.append(add_doc)
    composer.save(file_path)

    # Clean up temporary files
    try:
        os.remove(base_docx_file)
        os.remove(additional_docx_file)
    except Exception as cleanup_err:
        print(f"Cleanup error: {cleanup_err}")