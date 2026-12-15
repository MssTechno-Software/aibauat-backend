# # documents.py
# import json
# import logging
# from datetime import datetime

# from models import db, Project, Documentation, Conversation
# from services_v2 import openai_response
# import os
# import shutil
# from flask import Blueprint, request, jsonify, url_for

# from models import db, Project, Documentation, Conversation, SystemArchitectureDiagram
# from services_v2 import openai_response, format_mermaid_syntax, create_word_file
# from content import PROMPT_TEMPLATES, convert_json_to_markdown
# import os
# import re
# from flask import Blueprint, request, jsonify, url_for
# from docx import Document

# logger = logging.getLogger(__name__)
# documents_blueprint = Blueprint('documents', __name__)


# # ------------------------------------------------------------
# # Helper: Get project context from conversation
# # ------------------------------------------------------------
# def get_project_context(project_id: int) -> str:
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     project_context = ""

#     if conversation and conversation.conversation_data:
#         # Support both old and new keys
#         qa_list = (
#             conversation.conversation_data.get("conversation")
#             or conversation.conversation_data.get("QA")
#             or []
#         )
#         for qa in qa_list:
#             q = qa.get("Q") or qa.get("question") or ""
#             a = qa.get("A") or qa.get("answer") or ""
#             if q or a:
#                 project_context += f"Q: {q}\nA: {a}\n\n"

#     return project_context.strip()

# def generate_diagrams(project, context):
#     """Generate Mermaid / System / ERD diagrams and save them for the project."""
#     for diagram_type, template in PROMPT_TEMPLATES.items():
#         prompt = template.format(
#             project_title=project.ProjectName,
#             project_description=context,
#             database_schema="Derive the database schema from the project details above."
#         )
#         try:
#             raw = openai_response(prompt)
#             data = format_mermaid_syntax(raw) if diagram_type == "Mermaid Diagram" else raw
#         except Exception as e:
#             logger.error(f"Diagram generation failed for {diagram_type}: {e}")
#             continue

#         if not data:
#             continue

#         SystemArchitectureDiagram.query.filter_by(
#             ProjectID=project.ProjectID, DiagramType=diagram_type
#         ).delete(synchronize_session=False)
#         db.session.add(SystemArchitectureDiagram(
#             ProjectID=project.ProjectID,
#             DiagramName=f"{diagram_type} for {project.ProjectName}",
#             DiagramType=diagram_type,
#             DiagramData=data,
#             CreatedDate=datetime.now()
#         ))
#     db.session.commit()

# def extract_json_only(response_text: str) -> str:
#     """Extract pure JSON from LLM response"""
#     import re
#     match = re.search(r"```json\s*([\s\S]+?)\s*```", response_text)
#     if match:
#         json_text = match.group(1)
#     else:
#         json_match = re.search(r"(\{[\s\S]+\})", response_text)
#         json_text = json_match.group(1) if json_match else response_text

#     start = json_text.find('{')
#     end = json_text.rfind('}')
#     if start != -1 and end != -1:
#         return json_text[start:end + 1].strip()
#     return json_text.strip()


# # ------------------------------------------------------------
# # 1. GENERATE BRD (Business Requirements Document)
# # ------------------------------------------------------------
# @documents_blueprint.route('/generate-brd/<int:project_id>', methods=['POST'])
# def generate_brd(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     project_context = get_project_context(project_id)
#     if not project_context:
#         project_context = "No detailed conversation available. Use project name and general domain knowledge."

#     brd_prompt = f"""
# You are an expert Business Analyst. Create a professional Business Requirements Document (BRD) for the project **{project.ProjectName}**.

# Project Context / Conversation:
# {project_context}

# Generate a complete BRD with the following sections. Return ONLY a valid JSON object (no markdown, no extra text):

# {{
#   "Document Control": {{
#     "Version": "1.0",
#     "Date": "{datetime.now().strftime('%Y-%m-%d')}",
#     "Author": "Business Analyst",
#     "Status": "Draft"
#   }},
#   "Executive Summary": "2-3 paragraph overview of the business need and proposed solution",
#   "Business Objectives": ["list of clear business objectives"],
#   "Problem Statement": "Clear description of the current problem / pain points",
#   "Proposed Solution": "High-level description of the solution",
#   "Stakeholders": [
#     {{"Role": "...", "Responsibilities": "...", "Interest": "..."}}
#   ],
#   "Business Requirements": [
#     {{"ID": "BR-001", "Requirement": "...", "Priority": "High/Medium/Low", "Rationale": "..."}}
#   ],
#   "Business Rules": ["list of important business rules"],
#   "Assumptions": ["list"],
#   "Constraints": ["list"],
#   "Success Metrics / KPIs": ["list of measurable success criteria"],
#   "Out of Scope": ["list"],
#   "Risks and Mitigations": [
#     {{"Risk": "...", "Impact": "High/Medium/Low", "Mitigation": "..."}}
#   ]
# }}
# """

#     try:
#         response_text = openai_response(brd_prompt)
#         brd_raw = extract_json_only(response_text)
#         brd_content = json.loads(brd_raw)
#     except Exception as e:
#         logger.error(f"BRD generation failed: {e}")
#         return jsonify({"error": "Failed to generate BRD", "details": str(e)}), 500

#     # Save to database
#     Documentation.query.filter_by(ProjectID=project_id, DocumentType="BRD").delete()
#     new_doc = Documentation(
#         ProjectID=project_id,
#         DocumentType="BRD",
#         ProjectName=project.ProjectName,
#         DocumentTitle=f"BRD for {project.ProjectName}",
#         DocumentContent=json.dumps(brd_content),
#         CreatedDate=datetime.now(),
#         LastModifiedDate=datetime.now()
#     )
#     db.session.add(new_doc)
#     db.session.commit()

#     return jsonify({
#         "message": "BRD generated successfully",
#         "document_type": "BRD",
#         "project_id": project_id,
#         "brd": brd_content
#     }), 200


# # ------------------------------------------------------------
# # 2. GENERATE SRD (Software / System Requirements Document)
# # ------------------------------------------------------------
# @documents_blueprint.route('/generate-srd/<int:project_id>', methods=['POST'])
# def generate_srd(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     project_context = get_project_context(project_id)
#     if not project_context:
#         project_context = "No detailed conversation available. Use project name and general domain knowledge."

#     srd_prompt = f"""
# You are an expert Systems Analyst. Create a detailed Software/System Requirements Document (SRD) for the project **{project.ProjectName}**.

# Project Context / Conversation:
# {project_context}

# Generate a complete SRD with the following sections. Return ONLY a valid JSON object (no markdown, no extra text):

# {{
#   "Document Control": {{
#     "Version": "1.0",
#     "Date": "{datetime.now().strftime('%Y-%m-%d')}",
#     "Author": "Systems Analyst",
#     "Status": "Draft"
#   }},
#   "Introduction": {{
#     "Purpose": "...",
#     "Scope": "...",
#     "Definitions": {{"Term": "Definition"}}
#   }},
#   "Overall Description": {{
#     "Product Perspective": "...",
#     "User Classes and Characteristics": ["..."],
#     "Operating Environment": "...",
#     "Design and Implementation Constraints": ["..."]
#   }},
#   "Functional Requirements": [
#     {{
#       "ID": "FR-001",
#       "Title": "...",
#       "Description": "...",
#       "Priority": "High/Medium/Low",
#       "Input": "...",
#       "Process": "...",
#       "Output": "..."
#     }}
#   ],
#   "Non-Functional Requirements": {{
#     "Performance": ["..."],
#     "Security": ["..."],
#     "Usability": ["..."],
#     "Reliability": ["..."],
#     "Scalability": ["..."],
#     "Compliance": ["..."]
#   }},
#   "System Interfaces": {{
#     "User Interfaces": ["..."],
#     "Hardware Interfaces": ["..."],
#     "Software Interfaces": ["..."],
#     "Communication Interfaces": ["..."]
#   }},
#   "Data Requirements": ["..."],
#   "Assumptions and Dependencies": ["..."]
# }}
# """

#     try:
#         response_text = openai_response(srd_prompt)
#         srd_raw = extract_json_only(response_text)
#         srd_content = json.loads(srd_raw)
#     except Exception as e:
#         logger.error(f"SRD generation failed: {e}")
#         return jsonify({"error": "Failed to generate SRD", "details": str(e)}), 500

#     # Save to database
#     Documentation.query.filter_by(ProjectID=project_id, DocumentType="SRD").delete()
#     new_doc = Documentation(
#         ProjectID=project_id,
#         DocumentType="SRD",
#         ProjectName=project.ProjectName,
#         DocumentTitle=f"SRD for {project.ProjectName}",
#         DocumentContent=json.dumps(srd_content),
#         CreatedDate=datetime.now(),
#         LastModifiedDate=datetime.now()
#     )
#     db.session.add(new_doc)
#     db.session.commit()

#     return jsonify({
#         "message": "SRD generated successfully",
#         "document_type": "SRD",
#         "project_id": project_id,
#         "srd": srd_content
#     }), 200


# # ------------------------------------------------------------
# # 3. INTELLIGENT ENDPOINT - Analyze message + Ask questions OR Generate BRD + SRD
# # ------------------------------------------------------------
# @documents_blueprint.route('/requirements-intake/<int:project_id>', methods=['POST'])
# def requirements_intake(project_id):
#     """
#     Smart endpoint:
#     - User sends a requirement message
#     - AI checks if enough information is present to create good BRD + SRD
#     - If missing information → returns clarifying questions
#     - If enough information → generates both BRD and SRD and saves them
#     """
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     data = request.get_json() or {}
#     user_message = data.get("message", "").strip()

#     if not user_message:
#         return jsonify({"error": "Please provide a 'message' field with your requirements"}), 400

#     # Get existing conversation context
#     existing_context = get_project_context(project_id)

#     # Step 1: Analyze if we have enough information
#     analysis_prompt = f"""
# You are a senior Business Analyst. Your job is to decide whether we have enough information to create a high-quality Business Requirements Document (BRD) and Software Requirements Document (SRD).

# Project Name: {project.ProjectName}

# Existing Conversation Context:
# {existing_context if existing_context else "None"}

# New User Message:
# {user_message}

# Evaluate the following critical areas. Mark each as "Present" or "Missing":
# 1. Clear business problem / pain point
# 2. Target users / roles
# 3. Main features / functionalities
# 4. Business goals / success metrics
# 5. Any constraints (budget, timeline, technology, compliance)
# 6. Scope boundaries (what is in / out of scope)

# Return ONLY a valid JSON object in this exact format:

# {{
#   "enough_information": true/false,
#   "missing_areas": ["list of missing critical areas"],
#   "clarifying_questions": [
#     "Question 1?",
#     "Question 2?",
#     "Question 3?"
#   ],
#   "summary_of_understanding": "Short summary of what you understood so far"
# }}

# Rules:
# - If enough_information is true → clarifying_questions should be empty array
# - Ask maximum 4 focused clarifying questions
# - Questions should be specific and help fill the biggest gaps
# """

#     try:
#         analysis_text = openai_response(analysis_prompt)
#         analysis = json.loads(extract_json_only(analysis_text))
#     except Exception as e:
#         logger.error(f"Analysis failed: {e}")
#         return jsonify({"error": "Failed to analyze requirements", "details": str(e)}), 500

#     # Case 1: Not enough information → return questions
#     if not analysis.get("enough_information", False):
#         return jsonify({
#             "status": "need_more_info",
#             "message": "I need some more details before I can generate high-quality BRD and SRD documents.",
#             "summary_of_understanding": analysis.get("summary_of_understanding"),
#             "missing_areas": analysis.get("missing_areas", []),
#             "clarifying_questions": analysis.get("clarifying_questions", []),
#             "next_action": "Please answer the clarifying questions and send another message."
#         }), 200

#     # Case 2: Enough information → Generate both BRD and SRD
#     # First, save the new user message into conversation (optional but recommended)
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     if conversation:
#         qa_list = conversation.conversation_data.get("conversation") or []
#     else:
#         qa_list = []
#         conversation = Conversation(project_id=project_id, conversation_data={"conversation": []})
#         db.session.add(conversation)

#     qa_list.append({
#         "Q": "User requirement message",
#         "A": user_message
#     })
#     conversation.conversation_data = {"conversation": qa_list}
#     db.session.commit()

#     # Now generate both documents by calling the internal logic
#     # (We reuse the same prompts)
  
#     full_context = get_project_context(project_id)
#     generate_diagrams(project, full_context)
#     # --- Generate BRD ---
#     brd_prompt = f"""
# You are an expert Business Analyst. Create a professional Business Requirements Document (BRD) for **{project.ProjectName}**.

# Full Context:
# {full_context}

# Return ONLY valid JSON with these keys:
# Document Control, Executive Summary, Business Objectives, Problem Statement, Proposed Solution, Stakeholders, Business Requirements, Business Rules, Assumptions, Constraints, Success Metrics / KPIs, Out of Scope, Risks and Mitigations
# """

#     srd_prompt = f"""
# You are an expert Systems Analyst. Create a detailed Software Requirements Document (SRD) for **{project.ProjectName}**.

# Full Context:
# {full_context}

# Return ONLY valid JSON with these keys:
# Document Control, Introduction, Overall Description, Functional Requirements, Non-Functional Requirements, System Interfaces, Data Requirements, Assumptions and Dependencies
# """

#     try:
#         brd_raw = extract_json_only(openai_response(brd_prompt))
#         brd_content = json.loads(brd_raw)

#         srd_raw = extract_json_only(openai_response(srd_prompt))
#         srd_content = json.loads(srd_raw)
#     except Exception as e:
#         logger.error(f"Document generation failed: {e}")
#         return jsonify({"error": "Failed to generate documents", "details": str(e)}), 500

#     # Save both documents
#     for doc_type, content in [("BRD", brd_content), ("SRD", srd_content)]:
#         Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).delete()
#         new_doc = Documentation(
#             ProjectID=project_id,
#             DocumentType=doc_type,
#             ProjectName=project.ProjectName,
#             DocumentTitle=f"{doc_type} for {project.ProjectName}",
#             DocumentContent=json.dumps(content),
#             CreatedDate=datetime.now(),
#             LastModifiedDate=datetime.now()
#         )
#         db.session.add(new_doc)

#     db.session.commit()

#     return jsonify({
#         "status": "documents_generated",
#         "message": "Enough information received. BRD and SRD have been generated successfully.",
#         "summary_of_understanding": analysis.get("summary_of_understanding"),
#         "brd": brd_content,
#         "srd": srd_content
#     }), 200


# # ------------------------------------------------------------
# # Helpers for the new endpoints
# # ------------------------------------------------------------
# def _brd_prompt(project, context):
#     return f"""
# You are an expert Business Analyst. Create a professional Business Requirements Document (BRD) for the project **{project.ProjectName}**.

# Project Context / Conversation:
# {context}

# Return ONLY a valid JSON object (no markdown, no extra text) with exactly these keys:

# {{
#   "Document Control": {{"Version": "1.0", "Date": "{datetime.now().strftime('%Y-%m-%d')}", "Author": "Business Analyst", "Status": "Draft"}},
#   "Executive Summary": "2-3 paragraph overview of the business need and proposed solution",
#   "Business Objectives": ["clear business objectives"],
#   "Problem Statement": "current problem / pain points",
#   "Proposed Solution": "high-level description of the solution",
#   "Stakeholders": [{{"Role": "...", "Responsibilities": "...", "Interest": "..."}}],
#   "Business Requirements": [{{"ID": "BR-001", "Requirement": "...", "Priority": "High/Medium/Low", "Rationale": "..."}}],
#   "Business Rules": ["important business rules"],
#   "Assumptions": ["..."],
#   "Constraints": ["..."],
#   "Success Metrics / KPIs": ["measurable success criteria"],
#   "Out of Scope": ["..."],
#   "Risks and Mitigations": [{{"Risk": "...", "Impact": "High/Medium/Low", "Mitigation": "..."}}]
# }}
# """


# def _srd_prompt(project, context):
#     return f"""
# You are an expert Systems Analyst. Create a detailed Software/System Requirements Document (SRD) for the project **{project.ProjectName}**.

# Project Context / Conversation:
# {context}

# Return ONLY a valid JSON object (no markdown, no extra text) with exactly these keys:

# {{
#   "Document Control": {{"Version": "1.0", "Date": "{datetime.now().strftime('%Y-%m-%d')}", "Author": "Systems Analyst", "Status": "Draft"}},
#   "Introduction": {{"Purpose": "...", "Scope": "...", "Definitions": {{"Term": "Definition"}}}},
#   "Overall Description": {{
#     "Product Perspective": "...",
#     "User Classes and Characteristics": ["..."],
#     "Operating Environment": "...",
#     "Design and Implementation Constraints": ["..."]
#   }},
#   "Functional Requirements": [
#     {{"ID": "FR-001", "Title": "...", "Description": "...", "Priority": "High/Medium/Low", "Input": "...", "Process": "...", "Output": "..."}}
#   ],
#   "Non-Functional Requirements": {{
#     "Performance": ["..."], "Security": ["..."], "Usability": ["..."],
#     "Reliability": ["..."], "Scalability": ["..."], "Compliance": ["..."]
#   }},
#   "System Interfaces": {{
#     "User Interfaces": ["..."], "Hardware Interfaces": ["..."],
#     "Software Interfaces": ["..."], "Communication Interfaces": ["..."]
#   }},
#   "Data Requirements": ["..."],
#   "Assumptions and Dependencies": ["..."]
# }}
# """


# def _generate_json_document(prompt):
#     return json.loads(extract_json_only(openai_response(prompt)))


# def _save_document(project, doc_type, content):
#     Documentation.query.filter_by(ProjectID=project.ProjectID, DocumentType=doc_type).delete()
#     db.session.add(Documentation(
#         ProjectID=project.ProjectID,
#         DocumentType=doc_type,
#         ProjectName=project.ProjectName,
#         DocumentTitle=f"{doc_type} for {project.ProjectName}",
#         DocumentContent=json.dumps(content),
#         CreatedDate=datetime.now().date(),
#         LastModifiedDate=datetime.now().date()
#     ))


# def _append_requirement_message(project_id, message):
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     if conversation:
#         qa_list = list((conversation.conversation_data or {}).get("conversation") or [])
#     else:
#         qa_list = []
#         conversation = Conversation(project_id=project_id, conversation_data={"conversation": []})
#         db.session.add(conversation)
#     qa_list.append({"Q": "User requirement message", "A": message})
#     conversation.conversation_data = {"conversation": qa_list}
#     db.session.commit()


# def _safe_name(text):
#     return re.sub(r"[^A-Za-z0-9_-]+", "_", text or "project").strip("_") or "project"

# # ------------------------------------------------------------
# # 4. DOWNLOAD BRD + SRD AS WORD DOCUMENTS
# #    (wired through openapi.yaml: documents.download_brd_srd_documentation)
# # ------------------------------------------------------------
# def _add_table(doc, rows):
#     """Render a list of dicts as a Word table."""
#     headers = []
#     for row in rows:
#         for key in row.keys():
#             if key not in headers:
#                 headers.append(key)

#     table = doc.add_table(rows=1, cols=len(headers))
#     table.style = "Table Grid"
#     for i, header in enumerate(headers):
#         cell = table.rows[0].cells[i]
#         cell.text = ""
#         cell.paragraphs[0].add_run(str(header)).bold = True

#     for row in rows:
#         cells = table.add_row().cells
#         for i, header in enumerate(headers):
#             value = row.get(header, "")
#             if isinstance(value, (list, dict)):
#                 value = json.dumps(value, ensure_ascii=False)
#             cells[i].text = str(value)
#     doc.add_paragraph()


# def _add_value(doc, value, level=2):
#     """Recursively render JSON (dict / list / text) into the Word document."""
#     if isinstance(value, dict):
#         for key, val in value.items():
#             if isinstance(val, (dict, list)):
#                 doc.add_heading(str(key), level=min(level, 4))
#                 _add_value(doc, val, level + 1)
#             else:
#                 p = doc.add_paragraph()
#                 p.add_run(f"{key}: ").bold = True
#                 p.add_run(str(val))
#     elif isinstance(value, list):
#         if value and all(isinstance(item, dict) for item in value):
#             _add_table(doc, value)
#         else:
#             for item in value:
#                 if isinstance(item, (dict, list)):
#                     _add_value(doc, item, level)
#                 else:
#                     doc.add_paragraph(str(item), style="List Bullet")
#     else:
#         doc.add_paragraph(str(value))


# def _build_word_doc(file_path, title, content):
#     doc = Document()
#     doc.add_heading(title, 0)
#     for section, value in content.items():
#         doc.add_heading(str(section), 1)
#         _add_value(doc, value, 2)
#     doc.save(file_path)


# def download_brd_srd_documentation(project_id: int):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     static_dir = os.path.join(os.getcwd(), "static")
#     os.makedirs(static_dir, exist_ok=True)
#     safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", project.ProjectName).strip("_")

#     links = {}
#     missing = []

#     for doc_type in ("BRD", "SRD"):
#         record = Documentation.query.filter_by(
#             ProjectID=project_id, DocumentType=doc_type
#         ).first()
#         if not record:
#             missing.append(doc_type)
#             continue

#         try:
#             content = json.loads(record.DocumentContent)
#         except Exception as e:
#             logger.error(f"Error parsing stored {doc_type} content: {e}")
#             return jsonify({
#                 "error": f"Failed to parse stored {doc_type} content",
#                 "details": str(e)
#             }), 500

#         file_name = f"{doc_type}_{safe_name}_{project.ProjectID}.docx"
#         file_path = os.path.join(static_dir, file_name)

#         try:
#             _build_word_doc(
#                 file_path,
#                 f"{doc_type} for {project.ProjectName}",
#                 content
#             )
#         except Exception as e:
#             logger.error(f"Error creating {doc_type} Word document: {e}")
#             return jsonify({
#                 "error": f"Failed to create {doc_type} Word document",
#                 "details": str(e)
#             }), 500

#         links[doc_type] = url_for("static", filename=file_name, _external=True)

#     if missing:
#         return jsonify({
#             "error": f"{' and '.join(missing)} not found for this project. "
#                      f"Generate them first using /requirements-intake/{project_id}"
#         }), 404

#     return jsonify({
#         "brd_download_link": links["BRD"],
#         "srd_download_link": links["SRD"]
#     }), 200

# # ------------------------------------------------------------
# # 4. GENERATE BRD + SRD CONTENT (one endpoint)
# #    POST /generate-documents/<project_id>
# #    Body (optional): {"message": "full requirement text"}
# # ------------------------------------------------------------
# @documents_blueprint.route('/generate-documents/<int:project_id>', methods=['POST'])
# def generate_documents(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     data = request.get_json(silent=True) or {}
#     message = (data.get("message") or "").strip()
#     if message:
#         _append_requirement_message(project_id, message)

#     context = get_project_context(project_id)
#     if not context:
#         return jsonify({
#             "error": "No requirements found for this project",
#             "hint": "Send a 'message' in the request body or use /requirements-intake first"
#         }), 400

#     try:
#         # BRD and SRD are independent, so generate both at the same time
#         with ThreadPoolExecutor(max_workers=2) as pool:
#             brd_future = pool.submit(_generate_json_document, _brd_prompt(project, context))
#             srd_future = pool.submit(_generate_json_document, _srd_prompt(project, context))
#             brd_content = brd_future.result()
#             srd_content = srd_future.result()
#     except Exception as e:
#         logger.error(f"Document generation failed: {e}")
#         return jsonify({"error": "Failed to generate documents", "details": str(e)}), 500

#     _save_document(project, "BRD", brd_content)
#     _save_document(project, "SRD", srd_content)
#     db.session.commit()

#     return jsonify({
#         "message": "BRD and SRD generated successfully",
#         "project_id": project_id,
#         "brd": brd_content,
#         "srd": srd_content,
#         "download_endpoint": url_for('documents.download_documents', project_id=project_id, _external=True)
#     }), 200


# # ------------------------------------------------------------
# # 5. DOWNLOAD BRD + SRD AS WORD FILES (one endpoint)
# #    GET /documents/download/<project_id>              -> links for both
# #    GET /documents/download/<project_id>?type=BRD     -> link for BRD only
# #    GET /documents/download/<project_id>?type=SRD&direct=true
# #                                                      -> file downloads straight away
# # ------------------------------------------------------------
# @documents_blueprint.route('/documents/download/<int:project_id>', methods=['GET'])
# def download_documents(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     doc_type = request.args.get("type", "ALL").upper()
#     direct = request.args.get("direct", "false").lower() == "true"
#     if doc_type not in ("ALL", "BRD", "SRD"):
#         return jsonify({"error": "type must be ALL, BRD or SRD"}), 400
#     if direct and doc_type == "ALL":
#         return jsonify({"error": "Use type=BRD or type=SRD together with direct=true"}), 400

#     wanted = ["BRD", "SRD"] if doc_type == "ALL" else [doc_type]

#     temp_dir = os.path.join(os.getcwd(), "temp")
#     static_dir = os.path.join(os.getcwd(), "static")
#     os.makedirs(temp_dir, exist_ok=True)
#     os.makedirs(static_dir, exist_ok=True)

#     results, missing, direct_path = [], [], None
#     for dtype in wanted:
#         record = Documentation.query.filter_by(ProjectID=project_id, DocumentType=dtype).first()
#         if not record:
#             missing.append(dtype)
#             continue
#         try:
#             content = json.loads(record.DocumentContent)
#         except Exception as e:
#             logger.error(f"Error parsing stored {dtype}: {e}")
#             return jsonify({"error": f"Failed to parse stored {dtype} content", "details": str(e)}), 500

#         file_name = f"{dtype}_{_safe_name(project.ProjectName)}_{project.ProjectID}.docx"
#         temp_path = os.path.join(temp_dir, file_name)
#         try:
#             build_document(dtype, content, project, temp_path)
#             shutil.copy(temp_path, os.path.join(static_dir, file_name))
#         except Exception as e:
#             logger.error(f"Error creating {dtype} Word document: {e}")
#             return jsonify({"error": f"Failed to create {dtype} Word document", "details": str(e)}), 500

#         direct_path = os.path.join(static_dir, file_name)
#         results.append({
#             "type": dtype,
#             "file_name": file_name,
#             "download_link": url_for('static', filename=file_name, _external=True)
#         })

#     if not results:
#         return jsonify({
#             "error": f"{' and '.join(missing)} not generated yet for this project",
#             "hint": f"Call POST /generate-documents/{project_id} first"
#         }), 404

#     if direct:
#         return send_file(direct_path, as_attachment=True, download_name=results[0]["file_name"])

#     response = {"project_id": project_id, "documents": results}
#     if missing:
#         response["not_generated"] = missing
#     return jsonify(response), 200


# @documents_blueprint.route('/documentation/BRD-SRD/<int:project_id>', methods=['GET'])
# def download_brd_srd(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     diagrams = [
#         {"DiagramType": d.DiagramType, "DiagramData": d.DiagramData}
#         for d in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
#     ]

#     output_dir = os.path.join(os.getcwd(), "temp")
#     static_dir = os.path.join(os.getcwd(), "static")
#     os.makedirs(output_dir, exist_ok=True)
#     os.makedirs(static_dir, exist_ok=True)

#     links = {}
#     for doc_type in ("BRD", "SRD"):
#         doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
#         if not doc:
#             return jsonify({"error": f"{doc_type} not found for this project. Generate it first."}), 404

#         try:
#             content = json.loads(doc.DocumentContent)
#         except Exception as e:
#             return jsonify({"error": f"Failed to parse stored {doc_type}", "details": str(e)}), 500

#         markdown = ""
#         for section, value in content.items():
#             markdown += f"## {section}\n\n"
#             if isinstance(value, (dict, list)):
#                 markdown += convert_json_to_markdown(value)
#             else:
#                 markdown += f"{value}\n"
#             markdown += "\n"

#         file_name = f"{doc_type}_{project.ProjectName}_{project.ProjectID}.docx"
#         file_path = os.path.join(output_dir, file_name)

#         try:
#             create_word_file(
#                 file_path=file_path,
#                 title=f"{doc_type} for {project.ProjectName}",
#                 content=markdown,
#                 project_title=project.ProjectName,
#                 diagrams=diagrams if doc_type == "SRD" else [],   # diagrams at the end of SRD
#                 project_id=project.ProjectID
#             )
#             shutil.copy(file_path, os.path.join(static_dir, file_name))
#         except Exception as e:
#             logger.error(f"Error creating {doc_type} Word document: {e}")
#             return jsonify({"error": f"Failed to create {doc_type} Word document", "details": str(e)}), 500

#         links[doc_type] = url_for('static', filename=file_name, _external=True)

#     return jsonify({
#         "message": "BRD and SRD documents created successfully",
#         "brd_download_link": links["BRD"],
#         "srd_download_link": links["SRD"]
#     }), 200


# documents.py
import json
import logging
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
import shutil
from flask import url_for
from services_v2 import create_word_file
from content import convert_json_to_markdown
from flask import Blueprint, request, jsonify, url_for

from models import db, Project, Documentation, Conversation, SystemArchitectureDiagram
from services_v2 import openai_response, format_mermaid_syntax, create_word_file
from content import PROMPT_TEMPLATES, convert_json_to_markdown

logger = logging.getLogger(__name__)
documents_blueprint = Blueprint('documents', __name__)


def _doc_json_to_markdown(doc_json: dict) -> str:
    """Top-level keys become '## Heading' sections; values go through the existing converter."""
    md = ""
    for section, value in doc_json.items():
        md += f"## {section}\n\n"
        if isinstance(value, (dict, list)):
            md += convert_json_to_markdown(value) + "\n"
        else:
            md += f"{value}\n\n"
    return md

# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------
def get_project_context(project_id: int) -> str:
    """Build a text context from the stored conversation of a project."""
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    project_context = ""

    if conversation and conversation.conversation_data:
        qa_list = (
            conversation.conversation_data.get("conversation")
            or conversation.conversation_data.get("QA")
            or []
        )
        for qa in qa_list:
            q = qa.get("Q") or qa.get("question") or ""
            a = qa.get("A") or qa.get("answer") or ""
            if q or a:
                project_context += f"Q: {q}\nA: {a}\n\n"

    return project_context.strip()


def extract_json_only(response_text: str) -> str:
    """Extract pure JSON from an LLM response."""
    match = re.search(r"```json\s*([\s\S]+?)\s*```", response_text)
    if match:
        json_text = match.group(1)
    else:
        json_match = re.search(r"(\{[\s\S]+\})", response_text)
        json_text = json_match.group(1) if json_match else response_text

    start = json_text.find('{')
    end = json_text.rfind('}')
    if start != -1 and end != -1:
        return json_text[start:end + 1].strip()
    return json_text.strip()


def generate_diagrams(project, context):
    """Generate Mermaid / System / ERD diagrams and save them for the project."""
    for diagram_type, template in PROMPT_TEMPLATES.items():
        prompt = template.format(
            project_title=project.ProjectName,
            project_description=context,
            database_schema="Derive the database schema from the project details above."
        )
        try:
            raw = openai_response(prompt)
            data = format_mermaid_syntax(raw) if diagram_type == "Mermaid Diagram" else raw
        except Exception as e:
            logger.error(f"Diagram generation failed for {diagram_type}: {e}")
            continue

        if not data:
            continue

        SystemArchitectureDiagram.query.filter_by(
            ProjectID=project.ProjectID, DiagramType=diagram_type
        ).delete(synchronize_session=False)
        db.session.add(SystemArchitectureDiagram(
            ProjectID=project.ProjectID,
            DiagramName=f"{diagram_type} for {project.ProjectName}",
            DiagramType=diagram_type,
            DiagramData=data,
            CreatedDate=datetime.now()
        ))
    db.session.commit()


def _brd_prompt(project, context):
    return f"""
You are an expert Business Analyst. Create a professional Business Requirements Document (BRD) for the project **{project.ProjectName}**.

Project Context / Conversation:
{context}

Return ONLY a valid JSON object (no markdown, no extra text) with exactly these keys:

{{
  "Document Control": {{"Version": "1.0", "Date": "{datetime.now().strftime('%Y-%m-%d')}", "Author": "Business Analyst", "Status": "Draft"}},
  "Executive Summary": "2-3 paragraph overview of the business need and proposed solution",
  "Business Objectives": ["clear business objectives"],
  "Problem Statement": "current problem / pain points",
  "Proposed Solution": "high-level description of the solution",
  "Stakeholders": [{{"Role": "...", "Responsibilities": "...", "Interest": "..."}}],
  "Business Requirements": [{{"ID": "BR-001", "Requirement": "...", "Priority": "High/Medium/Low", "Rationale": "..."}}],
  "Business Rules": ["important business rules"],
  "Assumptions": ["..."],
  "Constraints": ["..."],
  "Success Metrics / KPIs": ["measurable success criteria"],
  "Out of Scope": ["..."],
  "Risks and Mitigations": [{{"Risk": "...", "Impact": "High/Medium/Low", "Mitigation": "..."}}]
}}
"""


def _srd_prompt(project, context):
    return f"""
You are an expert Systems Analyst. Create a detailed Software/System Requirements Document (SRD) for the project **{project.ProjectName}**.

Project Context / Conversation:
{context}

Return ONLY a valid JSON object (no markdown, no extra text) with exactly these keys:

{{
  "Document Control": {{"Version": "1.0", "Date": "{datetime.now().strftime('%Y-%m-%d')}", "Author": "Systems Analyst", "Status": "Draft"}},
  "Introduction": {{"Purpose": "...", "Scope": "...", "Definitions": {{"Term": "Definition"}}}},
  "Overall Description": {{
    "Product Perspective": "...",
    "User Classes and Characteristics": ["..."],
    "Operating Environment": "...",
    "Design and Implementation Constraints": ["..."]
  }},
  "Functional Requirements": [
    {{"ID": "FR-001", "Title": "...", "Description": "...", "Priority": "High/Medium/Low", "Input": "...", "Process": "...", "Output": "..."}}
  ],
  "Non-Functional Requirements": {{
    "Performance": ["..."], "Security": ["..."], "Usability": ["..."],
    "Reliability": ["..."], "Scalability": ["..."], "Compliance": ["..."]
  }},
  "System Interfaces": {{
    "User Interfaces": ["..."], "Hardware Interfaces": ["..."],
    "Software Interfaces": ["..."], "Communication Interfaces": ["..."]
  }},
  "Data Requirements": ["..."],
  "Assumptions and Dependencies": ["..."]
}}
"""


def _generate_json_document(prompt):
    return json.loads(extract_json_only(openai_response(prompt)))


def _save_document(project, doc_type, content):
    Documentation.query.filter_by(
        ProjectID=project.ProjectID, DocumentType=doc_type
    ).delete(synchronize_session=False)
    db.session.add(Documentation(
        ProjectID=project.ProjectID,
        DocumentType=doc_type,
        ProjectName=project.ProjectName,
        DocumentTitle=f"{doc_type} for {project.ProjectName}",
        DocumentContent=json.dumps(content),
        CreatedDate=datetime.now().date(),
        LastModifiedDate=datetime.now().date()
    ))


def _append_requirement_message(project_id, message):
    """Store the user's requirement message in the project conversation."""
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if conversation:
        qa_list = list((conversation.conversation_data or {}).get("conversation") or [])
    else:
        qa_list = []
        conversation = Conversation(project_id=project_id, conversation_data={"conversation": []})
        db.session.add(conversation)

    qa_list.append({"Q": "User requirement message", "A": message})
    conversation.conversation_data = {"conversation": qa_list}
    db.session.commit()


def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text or "project").strip("_") or "project"


# ------------------------------------------------------------
# 1. REQUIREMENTS INTAKE
#    POST /requirements-intake/<project_id>
#    Body: {"message": "full requirement text"}
#    - Not enough info  -> returns clarifying questions
#    - Enough info      -> generates BRD + SRD (+ diagrams) and saves them
# ------------------------------------------------------------
@documents_blueprint.route('/requirements-intake/<int:project_id>', methods=['POST'])
def requirements_intake(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    if not user_message:
        return jsonify({"error": "Please provide a 'message' field with your requirements"}), 400

    # Context from earlier messages (before this one is stored)
    existing_context = get_project_context(project_id)

    # Step 1: check whether we have enough information
    analysis_prompt = f"""
You are a senior Business Analyst. Your job is to decide whether we have enough information to create a high-quality Business Requirements Document (BRD) and Software Requirements Document (SRD).

Project Name: {project.ProjectName}

Existing Conversation Context:
{existing_context if existing_context else "None"}

New User Message:
{user_message}

Evaluate the following critical areas. Mark each as "Present" or "Missing":
1. Clear business problem / pain point
2. Target users / roles
3. Main features / functionalities
4. Business goals / success metrics
5. Any constraints (budget, timeline, technology, compliance)
6. Scope boundaries (what is in / out of scope)

Return ONLY a valid JSON object in this exact format:

{{
  "enough_information": true/false,
  "missing_areas": ["list of missing critical areas"],
  "clarifying_questions": [
    "Question 1?",
    "Question 2?",
    "Question 3?"
  ],
  "summary_of_understanding": "Short summary of what you understood so far"
}}

Rules:
- If enough_information is true -> clarifying_questions should be empty array
- Ask maximum 4 focused clarifying questions
- Questions should be specific and help fill the biggest gaps
"""

    try:
        analysis = json.loads(extract_json_only(openai_response(analysis_prompt)))
    except Exception as e:
        logger.error(f"Analysis failed: {e}")
        return jsonify({"error": "Failed to analyze requirements", "details": str(e)}), 500

    # Always store the message, so the next request has the full context
    _append_requirement_message(project_id, user_message)

    # Case 1: not enough information -> ask questions
    if not analysis.get("enough_information", False):
        return jsonify({
            "status": "need_more_info",
            "message": "I need some more details before I can generate high-quality BRD and SRD documents.",
            "summary_of_understanding": analysis.get("summary_of_understanding"),
            "missing_areas": analysis.get("missing_areas", []),
            "clarifying_questions": analysis.get("clarifying_questions", []),
            "next_action": "Please answer the clarifying questions and send another message."
        }), 200

    # Case 2: enough information -> generate BRD + SRD
    full_context = get_project_context(project_id)

    try:
        # BRD and SRD are independent, so generate both at the same time
        with ThreadPoolExecutor(max_workers=2) as pool:
            brd_future = pool.submit(_generate_json_document, _brd_prompt(project, full_context))
            srd_future = pool.submit(_generate_json_document, _srd_prompt(project, full_context))
            brd_content = brd_future.result()
            srd_content = srd_future.result()
    except Exception as e:
        logger.error(f"Document generation failed: {e}")
        return jsonify({"error": "Failed to generate documents", "details": str(e)}), 500

    _save_document(project, "BRD", brd_content)
    _save_document(project, "SRD", srd_content)
    db.session.commit()

    # Diagrams (added at the end of the SRD Word file)
    generate_diagrams(project, full_context)

    return jsonify({
        "status": "documents_generated",
        "message": "Enough information received. BRD and SRD have been generated successfully.",
        "summary_of_understanding": analysis.get("summary_of_understanding"),
        "brd": brd_content,
        "srd": srd_content
    }), 200


# ------------------------------------------------------------
# 2. DOWNLOAD BRD + SRD AS WORD DOCUMENTS
#    GET /documentation/BRD-SRD/<project_id>
# ------------------------------------------------------------
@documents_blueprint.route('/documentation/BRD-SRD/<int:project_id>', methods=['GET'])
def download_brd_srd(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    diagrams = [
        {"DiagramType": d.DiagramType, "DiagramData": d.DiagramData}
        for d in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
    ]

    output_dir = os.path.join(os.getcwd(), "temp")
    static_dir = os.path.join(os.getcwd(), "static")
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(static_dir, exist_ok=True)

    links = {}
    for doc_type in ("BRD", "SRD"):
        doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
        if not doc:
            return jsonify({
                "error": f"{doc_type} not found for this project. "
                         f"Send your requirements to /requirements-intake/{project_id} first."
            }), 404

        try:
            content = json.loads(doc.DocumentContent)
        except Exception as e:
            logger.error(f"Error parsing stored {doc_type}: {e}")
            return jsonify({"error": f"Failed to parse stored {doc_type}", "details": str(e)}), 500

        markdown = ""
        for section, value in content.items():
            markdown += f"## {section}\n\n"
            if isinstance(value, (dict, list)):
                markdown += convert_json_to_markdown(value)
            else:
                markdown += f"{value}\n"
            markdown += "\n"

        file_name = f"{doc_type}_{_safe_name(project.ProjectName)}_{project.ProjectID}.docx"
        file_path = os.path.join(output_dir, file_name)

        try:
            create_word_file(
                file_path=file_path,
                title=f"{doc_type} for {project.ProjectName}",
                content=markdown,
                project_title=project.ProjectName,
                diagrams=diagrams if doc_type == "SRD" else [],  # diagrams at the end of SRD
                project_id=project.ProjectID
            )
            shutil.copy(file_path, os.path.join(static_dir, file_name))
        except Exception as e:
            logger.error(f"Error creating {doc_type} Word document: {e}")
            return jsonify({"error": f"Failed to create {doc_type} Word document", "details": str(e)}), 500

        links[doc_type] = url_for('static', filename=file_name, _external=True)

    return jsonify({
        "message": "BRD and SRD documents created successfully",
        "brd_download_link": links["BRD"],
        "srd_download_link": links["SRD"]
    }), 200


 #2) the endpoint (same operationId as openapi.yaml: documents.download_brd_srd_documentation)
@documents_blueprint.route('/documentation/BRD-SRD/<int:project_id>', methods=['GET'])
def download_brd_srd_documentation(project_id: int):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    links = {}
    static_dir = os.path.join(os.getcwd(), "static")
    temp_dir = os.path.join(os.getcwd(), "temp")
    os.makedirs(static_dir, exist_ok=True)
    os.makedirs(temp_dir, exist_ok=True)

    for doc_type, key in [("BRD", "brd_download_link"), ("SRD", "srd_download_link")]:
        doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
        if not doc:
            return jsonify({"error": f"{doc_type} not found for this project. Run requirements-intake first."}), 404

        try:
            content_json = json.loads(doc.DocumentContent)
            markdown_content = _doc_json_to_markdown(content_json)

            file_name = f"{doc_type}_{project.ProjectName}_{project.ProjectID}.docx"
            file_path = os.path.join(temp_dir, file_name)
            create_word_file(
                file_path=file_path,
                title=f"{doc_type} for {project.ProjectName}",
                content=markdown_content,
                project_title=project.ProjectName,
                project_id=project.ProjectID,
            )
            shutil.copy(file_path, os.path.join(static_dir, file_name))
            links[key] = url_for('static', filename=file_name, _external=True)
        except Exception as e:
            logger.error(f"Failed to build {doc_type} Word file: {e}")
            return jsonify({
                "error": "Failed to parse the stored document or create the Word file.",
                "details": str(e)
            }), 500

    return jsonify(links), 200