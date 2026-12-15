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
# def get_project_context(project_id: int) -> str:
#     """Build a text context from the stored conversation of a project."""
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     project_context = ""

#     if conversation and conversation.conversation_data:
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

def get_project_context(project_id: int) -> str:
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if not conversation:
        return ""

    qa_list = conversation.conversation_data.get("conversation") or []
    
    # Simple summary + key facts extract
    raw_context = "\n".join([f"Q: {qa.get('Q')}\nA: {qa.get('A')}" for qa in qa_list])
    
    summary_prompt = f"""
    From the following Q&A, extract:
    1. Business problem
    2. Target users
    3. Key features
    4. Constraints
    5. Success metrics
    Return as structured text.
    
    Q&A:
    {raw_context}
    """
    return openai_response(summary_prompt, model="gpt-4o-mini", temperature=0.2)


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

def generate_diagrams(project, context):
    """Generate Mermaid / System / ERD diagrams and save them for the project."""
    from services_v2 import openai_text_response, format_mermaid_syntax

    for diagram_type, template in PROMPT_TEMPLATES.items():
        prompt = template.format(
            project_title=project.ProjectName,
            project_description=context,
            database_schema="Derive the database schema from the project details above."
        )
        try:
            # IMPORTANT: plain text, NOT JSON mode
            raw = openai_text_response(prompt, temperature=0.2)

            if diagram_type == "Mermaid Diagram":
                data = format_mermaid_syntax(raw)
            else:
                # PlantUML – light clean only
                data = raw.strip()
                data = re.sub(r"^```(?:plantuml)?\s*", "", data, flags=re.IGNORECASE)
                data = re.sub(r"\s*```$", "", data).strip()
                if not data.lower().startswith("@startuml"):
                    data = "@startuml\n" + data
                if not data.lower().endswith("@enduml"):
                    data = data + "\n@enduml"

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
    
def generate_brd_multi_step(project, context):
    # 1. Outline
    outline_prompt = f"""
    Create a detailed outline for BRD of project: {project.ProjectName}
    Context: {context}
    Return JSON with section names and 3-5 key points for each section.
    """
    outline = json.loads(extract_json_only(openai_response(outline_prompt, model="gpt-4o-mini")))

    # 2. Generate each major section
    sections = {}
    for section, points in outline.items():
        section_prompt = f"""
        Write the complete '{section}' section for BRD.
        Project: {project.ProjectName}
        Context: {context}
        Key points to cover: {points}
        Return only the content for this section as JSON value.
        """
        sections[section] = json.loads(...)[section]

    # 3. Final assembly + consistency check
    final_prompt = f"""
    Combine these sections into a complete professional BRD.
    Fix any inconsistencies, improve language, ensure all IDs are sequential.
    Sections: {json.dumps(sections)}
    """
    return json.loads(extract_json_only(openai_response(final_prompt, model="gpt-4o")))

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

def _brd_prompt(project, context):
    return f"""
You are a senior Business Analyst with 10+ years of experience writing professional Business Requirements Documents (BRDs) for enterprise software projects.

Your task is to create a high-quality, detailed, and realistic BRD for the project **{project.ProjectName}**.

### Project Context (from user conversations):
{context if context.strip() else "No detailed conversation available. Use only the project name and make reasonable, clearly marked assumptions."}

### Strict Instructions:
1. Return ONLY a valid JSON object. No markdown, no explanations, no extra text.
2. Use information from the Project Context as much as possible. Do NOT invent specific features, numbers, or stakeholders that are not supported by the context.
3. If important information is missing, write "To be confirmed" or make a clearly marked assumption (e.g., "Assumption: ...").
4. Keep language professional, clear, and concise.
5. Every Business Requirement must have a clear Rationale linked to the business problem.
6. Success Metrics must be measurable (include numbers, percentages, or timeframes where possible).
7. Priorities must be only: High / Medium / Low.

### Required JSON Structure (follow exactly):

{{
  "Document Control": {{
    "Version": "1.0",
    "Date": "{datetime.now().strftime('%Y-%m-%d')}",
    "Author": "Business Analyst",
    "Status": "Draft",
    "Project Name": "{project.ProjectName}"
  }},
  "Executive Summary": "Write 2-3 well-structured paragraphs covering: business problem, proposed solution, expected business value, and high-level scope.",
  "Business Objectives": [
    "Clear, outcome-focused business objective 1",
    "Clear, outcome-focused business objective 2"
  ],
  "Problem Statement": "Describe the current pain points, business impact, and why the current situation is not acceptable. Be specific.",
  "Proposed Solution": "High-level description of the solution. Focus on what the system will enable for the business, not technical details.",
  "Stakeholders": [
    {{
      "Role": "e.g. Product Owner / Business User / IT Manager",
      "Responsibilities": "What this role is responsible for in the project",
      "Interest": "High / Medium / Low",
      "Influence": "High / Medium / Low"
    }}
  ],
  "Business Requirements": [
    {{
      "ID": "BR-001",
      "Requirement": "Clear statement of what the business needs",
      "Priority": "High",
      "Rationale": "Why this requirement exists and how it supports the business objectives",
      "Source": "User conversation / Assumption"
    }}
  ],
  "Business Rules": [
    "Important business rule 1 that the system must enforce"
  ],
  "Assumptions": [
    "Assumption 1 (clearly stated)"
  ],
  "Constraints": [
    "Budget / Timeline / Technology / Regulatory constraint"
  ],
  "Success Metrics / KPIs": [
    "Measurable success criteria (e.g. Reduce processing time by 40%, Increase user adoption to 80% within 3 months)"
  ],
  "Out of Scope": [
    "Clear items that are intentionally excluded from this project"
  ],
  "Risks and Mitigations": [
    {{
      "Risk": "Description of the risk",
      "Impact": "High / Medium / Low",
      "Probability": "High / Medium / Low",
      "Mitigation": "How the risk will be reduced or handled"
    }}
  ]
}}
"""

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

def _srd_prompt(project, context):
    return f"""
You are a senior Systems Analyst / Solution Architect with strong experience in writing Software Requirements Specifications (SRS / SRD).

Create a detailed, structured, and realistic Software/System Requirements Document (SRD) for the project **{project.ProjectName}**.

### Project Context (from user conversations):
{context if context.strip() else "No detailed conversation available. Use only the project name and make reasonable, clearly marked assumptions."}

### Strict Instructions:
1. Return ONLY a valid JSON object. No markdown, no commentary, no extra text.
2. Base all content strictly on the Project Context. Do not invent major features that are not supported.
3. If information is missing, mark it as "To be confirmed" or state a clear assumption.
4. Functional Requirements must follow the format: Input → Process → Output.
5. Non-Functional Requirements must be specific and measurable wherever possible (e.g. response time, concurrent users, uptime %).
6. Use professional and precise language.
7. Requirement IDs must be sequential (FR-001, FR-002...).

### Required JSON Structure (follow exactly):

{{
  "Document Control": {{
    "Version": "1.0",
    "Date": "{datetime.now().strftime('%Y-%m-%d')}",
    "Author": "Systems Analyst",
    "Status": "Draft",
    "Project Name": "{project.ProjectName}"
  }},
  "Introduction": {{
    "Purpose": "Why this SRD is written and who the intended audience is",
    "Scope": "What is covered and what is not covered by this document",
    "Definitions": {{
      "Term1": "Clear definition",
      "Term2": "Clear definition"
    }}
  }},
  "Overall Description": {{
    "Product Perspective": "How this system fits into the larger business/system landscape",
    "User Classes and Characteristics": [
      "User role 1: Brief description of characteristics and needs",
      "User role 2: Brief description"
    ],
    "Operating Environment": "Expected technical environment (browser, mobile, OS, cloud, etc.)",
    "Design and Implementation Constraints": [
      "Technology, integration, performance, or regulatory constraints"
    ]
  }},
  "Functional Requirements": [
    {{
      "ID": "FR-001",
      "Title": "Short descriptive title",
      "Description": "What the system shall do",
      "Priority": "High / Medium / Low",
      "Input": "What data or action triggers this requirement",
      "Process": "What the system does",
      "Output": "What the system produces or the resulting state",
      "Acceptance Criteria": [
        "Clear, testable condition 1",
        "Clear, testable condition 2"
      ]
    }}
  ],
  "Non-Functional Requirements": {{
    "Performance": [
      "e.g. Page load time shall be under 2 seconds for 95% of requests"
    ],
    "Security": [
      "e.g. All sensitive data shall be encrypted at rest and in transit"
    ],
    "Usability": [
      "e.g. New users shall be able to complete core tasks within 10 minutes without training"
    ],
    "Reliability": [
      "e.g. System availability shall be 99.5% during business hours"
    ],
    "Scalability": [
      "e.g. System shall support up to 500 concurrent users"
    ],
    "Compliance": [
      "Any regulatory or company policy requirements"
    ]
  }},
  "System Interfaces": {{
    "User Interfaces": [
      "Key screens or UI characteristics"
    ],
    "Hardware Interfaces": [
      "Any hardware dependencies (if none, write 'None')"
    ],
    "Software Interfaces": [
      "External systems, APIs, databases the system must integrate with"
    ],
    "Communication Interfaces": [
      "Protocols, message formats, network requirements"
    ]
  }},
  "Data Requirements": [
    "Key data entities and important data rules"
  ],
  "Assumptions and Dependencies": [
    "Assumption or external dependency 1",
    "Assumption or external dependency 2"
  ]
}}
"""

# def _generate_json_document(prompt):
#     return json.loads(extract_json_only(openai_response(prompt)))

def _generate_json_document(prompt, max_retries=3):
    last_error = None
    for attempt in range(max_retries):
        try:
            raw = openai_response(prompt, temperature=0.25)
            print(f"\n=== Attempt {attempt+1} Raw Response ===\n{raw[:500]}...\n")  # debug కోసం
            
            cleaned = extract_json_only(raw)
            data = json.loads(cleaned)
            
            if isinstance(data, dict) and len(data) > 3:  # కనీసం కొన్ని keys ఉండాలి
                return data
                
        except Exception as e:
            last_error = e
            print(f"Attempt {attempt+1} failed: {e}")
    
    raise RuntimeError(f"Failed to generate valid document after retries. Last error: {last_error}")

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