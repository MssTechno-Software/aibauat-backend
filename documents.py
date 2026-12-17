# # documents.py
# """
# BRD + SRC generation with a built-in quality gate.

# Pipeline (POST /requirements-intake/<project_id>)
#   1. check the requirement message is detailed enough (else ask questions)
#   2. extract a structured PROJECT BRIEF from the raw text (no lossy summary)
#   3. generate the BRD section-group by section-group
#   4. score the BRD (100-point rubric in code + AI reviewer); revise weak parts
#      until the score >= DOC_TARGET_SCORE (default 95) or the round limit is hit
#   5. generate the SRC (traceable to the BRD ids) and run the same gate
#   6. save both, generate diagrams, return the documents + quality report

# Download (GET /documentation/BRD-SRC/<project_id>) returns links to both Word files.
# Each link is built on demand from the saved JSON (GET /documentation/download/<doc_type>/<project_id>),
# so it works on Cloud Run where local disk is temporary and per-instance.

# Optional environment variables (all have defaults)
#   DOC_MODEL=gpt-4o   DOC_FAST_MODEL=gpt-4o-mini   DOC_TARGET_SCORE=95
#   DOC_MAX_REVISION_ROUNDS=2   DOC_LLM_REVIEW=1   DOC_MAX_WORKERS=4
# """
# import hashlib
# import json
# import logging
# import os
# import re
# import tempfile
# import threading
# import uuid
# from concurrent.futures import ThreadPoolExecutor
# from datetime import datetime
# from services_v2 import (openai_response, openai_json_response, TruncatedError,
#                          reset_usage, get_usage)
# from flask import Blueprint, request, jsonify, url_for, Response, send_file

# from models import db, Project, Documentation, Conversation, SystemArchitectureDiagram
# from content import PROMPT_TEMPLATES
# from doc_export import (build_document, default_revision_history, default_signoff,
#                         FRONT_MATTER_KEYS)

# logger = logging.getLogger(__name__)
# documents_blueprint = Blueprint('documents', __name__)

# DOC_MODEL = os.getenv("DOC_MODEL", "gpt-4o-mini")
# FAST_MODEL = os.getenv("DOC_FAST_MODEL", "gpt-4o-mini")
# TARGET_SCORE = int(os.getenv("DOC_TARGET_SCORE", "80"))
# MAX_ROUNDS = int(os.getenv("DOC_MAX_REVISION_ROUNDS", "2"))
# LLM_REVIEW = os.getenv("DOC_LLM_REVIEW", "1") != "0"
# MAX_WORKERS = int(os.getenv("DOC_MAX_WORKERS", "4"))
# # model for the AI reviewer whose findings drive a rewrite (default = same as before)
# REVIEW_MODEL = os.getenv("DOC_REVIEW_MODEL", DOC_MODEL)
# # the review of the LAST round is only a report (nothing is rewritten after it) -> cheap model
# REPORT_REVIEW_MODEL = os.getenv("DOC_REPORT_REVIEW_MODEL", FAST_MODEL)

# # Cloud Run: only /tmp is writable (and it is per-instance and temporary)
# TEMP_DIR = tempfile.gettempdir()


# # ======================================================================
# # 1. Small utilities
# # ======================================================================
# def get_project_context(project_id: int) -> str:
#     """Full, verbatim Q&A text (no lossy summary) - this is what the documents are built from."""
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     if not conversation or not conversation.conversation_data:
#         return ""
#     qa_list = conversation.conversation_data.get("conversation") or []
#     return "\n\n".join(
#         f"Q: {qa.get('Q')}\nA: {qa.get('A')}" for qa in qa_list if qa.get("Q") or qa.get("A")
#     ).strip()


# def extract_json_only(response_text: str) -> str:
#     """Strips markdown fences / chatter and returns the outermost JSON object."""
#     text = (response_text or "").strip()
#     text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
#     text = re.sub(r"\s*```$", "", text)
#     start, end = text.find("{"), text.rfind("}")
#     if start != -1 and end > start:
#         return text[start:end + 1]
#     return text


# def _ask_json(prompt, model=None, max_tokens=12000, temperature=0.2, retries=3):
#     last = None
#     for attempt in range(1, retries + 1):
#         try:
#             raw = openai_json_response(prompt, model=model or DOC_MODEL,
#                                        temperature=temperature, max_tokens=max_tokens)
#             data = json.loads(extract_json_only(raw))
#             if isinstance(data, dict) and data:
#                 return data
#             last = ValueError("model returned empty or non-object JSON")
#         except TruncatedError as exc:
#             last = exc
#             if max_tokens >= 16000:
#                 break
#             max_tokens = min(max_tokens * 2, 16000)
#         except Exception as exc:
#             last = exc
#             logger.warning("JSON call failed (attempt %s/%s): %s", attempt, retries, exc)
#     raise RuntimeError(f"AI call failed after {retries} attempts: {last}")


# def _jd(obj, **kw):
#     """json.dumps without padding spaces: identical content, ~5-10% fewer prompt tokens."""
#     kw.setdefault("ensure_ascii", False)
#     kw.setdefault("separators", (",", ":"))
#     return json.dumps(obj, **kw)


# def _norm_key(s):
#     return re.sub(r"[^a-z0-9]", "", str(s).lower())


# def _pick(data, keys):
#     """Return {key: value} for the wanted keys, tolerant to small key-name differences."""
#     lookup = {_norm_key(k): v for k, v in data.items()}
#     out = {}
#     for k in keys:
#         if k in data:
#             out[k] = data[k]
#         elif _norm_key(k) in lookup:
#             out[k] = lookup[_norm_key(k)]
#     return out


# def _flat(v):
#     if v is None:
#         return ""
#     if isinstance(v, str):
#         return v
#     if isinstance(v, dict):
#         return " ".join(_flat(x) for x in v.values())
#     if isinstance(v, (list, tuple)):
#         return " ".join(_flat(x) for x in v)
#     return str(v)


# def _words(v):
#     return len(_flat(v).split())


# def _has_digit(v):
#     return bool(re.search(r"\d", _flat(v)))


# def _dicts(v):
#     return [i for i in v if isinstance(i, dict)] if isinstance(v, list) else []


# def _coerce(value, expected):
#     """Make the model output match the expected container type (list / dict / str)."""
#     if expected == "list":
#         if isinstance(value, list):
#             return value
#         if isinstance(value, dict):
#             lists = [x for x in value.values() if isinstance(x, list)]
#             if len(lists) == 1:
#                 return lists[0]
#             if value and all(isinstance(x, dict) for x in value.values()):
#                 return list(value.values())
#         return []
#     if expected == "str":
#         if isinstance(value, str):
#             return value
#         if isinstance(value, list):
#             return "\n\n".join(_flat(x) for x in value)
#         return _flat(value)
#     if expected == "dict":
#         return value if isinstance(value, dict) else {}
#     return value


# # ======================================================================
# # 2. Section specifications (used by prompts AND by the revision step)
# # ======================================================================
# BRD_SPEC = {
#     "Executive Summary": ("str",
#         'string with 3 paragraphs separated by a blank line: (1) the business need and the quantified problem, '
#         '(2) the proposed solution and the value it delivers, (3) scope, timeline and budget headline. 160-260 words.'),
#     "Business Background and Problem Statement": ("dict",
#         '{"Current Situation": str (60+ words), "Problem Statement": str (60+ words), '
#         '"Business Impact": [str, ...] (4+ bullets, quantified wherever the source gives numbers)}'),
#     "Business Objectives": ("list",
#         '[{"ID":"BO-001","Objective":str,"Measure":str,"Target":str (must contain a number),"Timeframe":str}] '
#         '- 4 to 6 SMART objectives'),
#     "Proposed Solution": ("dict",
#         '{"Overview": str (60+ words), "Key Capabilities": [str] (7-10 one-line items), "Expected Benefits": [str] (5+ items)}'),
#     "Scope": ("dict",
#         '{"In Scope": [str] (8-14 items), "Out of Scope": [str] (4+ items)}'),
#     "Stakeholders": ("list",
#         '[{"Role":str,"Responsibilities":str,"Interest":"High|Medium|Low","Influence":"High|Medium|Low"}] '
#         '- 6 to 10 rows, include external parties (payment gateway, SMS/email provider, regulators) when relevant'),
#     "Business Requirements": ("list",
#         '[{"ID":"BR-001","Requirement":"The business requires ... (one clear need)","Priority":"High|Medium|Low",'
#         '"Rationale":str (15+ words, explains the business value),"Linked Objective":"BO-001",'
#         '"Source":"Client input|Derived (best practice)"}]'),
#     "Business Rules": ("list",
#         '[{"ID":"BRL-001","Rule":str (precise, testable),"Applies To":"BR-001, BR-003"}] - 6+ rules '
#         '(policies, eligibility, cancellation/refund, approvals, limits ...)'),
#     "Assumptions": ("list", '[{"ID":"AS-001","Assumption":str,"Impact If Invalid":str}] - 4+ items'),
#     "Dependencies": ("list", '[{"ID":"DEP-001","Dependency":str,"Owner":str}] - 4+ items'),
#     "Constraints": ("list",
#         '[{"Type":"Budget|Timeline|Technology|Regulatory|Network|Other","Constraint":str}] - 4+ items taken from the source'),
#     "Success Metrics / KPIs": ("list",
#         '[{"ID":"KPI-001","KPI":str,"Baseline":str,"Target":str (number),"Timeframe":str,"Linked Objective":"BO-001"}] - 6 to 10 items'),
#     "Risks and Mitigations": ("list",
#         '[{"ID":"RSK-001","Risk":str,"Category":"Business|Technical|Compliance|Operational|Financial",'
#         '"Impact":"High|Medium|Low","Probability":"High|Medium|Low","Mitigation":str (concrete, 10+ words),"Owner":str}] '
#         '- 7+ risks; must include data privacy/compliance and security/payment risks when relevant'),
#     "Timeline and Milestones": ("list",
#         '[{"Milestone":str,"Target":str (week/month from kickoff),"Deliverable":str}] - 5+ items, consistent with the stated timeline'),
#     "Glossary": ("list", '[{"Term":str,"Definition":str}] - 8+ items'),
# }
# BRD_SECTIONS = list(BRD_SPEC.keys())
# BRD_PARTS = [
#     ("brd_part_a", ["Executive Summary", "Business Background and Problem Statement", "Business Objectives",
#                     "Proposed Solution", "Scope", "Stakeholders"]),
#     ("brd_part_b", ["Business Requirements", "Business Rules", "Assumptions", "Dependencies",
#                     "Constraints", "Success Metrics / KPIs"]),
#     ("brd_part_c", ["Risks and Mitigations", "Timeline and Milestones", "Glossary"]),
# ]

# FR_FORMAT = (
#     '{"Module":str,"Title":str,"Description":"The system shall ... (one atomic, testable capability)",'
#     '"Priority":"High|Medium|Low","Actors":[str],"Preconditions":[str],"Input":str (fields, types, limits),'
#     '"Process":str (numbered steps in one string: "1) ... 2) ..."),"Output":str,'
#     '"Validations and Business Rules":[str] (2+),"Error Handling":[str] (1+ : condition -> system response),'
#     '"Acceptance Criteria":[str] (3-6 items in Given/When/Then form; at least one negative case and one measurable criterion),'
#     '"Related BR":["BR-001"]}'
# )

# SRC_SPEC = {
#     "Introduction": ("dict",
#         '{"Purpose": str (40+ words), "Scope": str (50+ words), "Intended Audience": str (25+ words), '
#         '"Definitions, Acronyms and Abbreviations": [{"Term":str,"Definition":str}] (8+), '
#         '"References": [str] (3+), "Document Conventions": str (explain IDs, priorities and the word "shall")}'),
#     "Overall Description": ("dict",
#         '{"Product Perspective": str (50+ words), "Product Functions Summary": [str] (8+), '
#         '"User Classes and Characteristics": [{"Role":str,"Description":str,"Key Needs":str,"Access Level":str}] (4+), '
#         '"Operating Environment": [str] (3+), "Design and Implementation Constraints": [str] (4+), '
#         '"Assumptions and Dependencies": [str] (4+)}'),
#     "Functional Requirements": ("list", "[" + FR_FORMAT + "]"),
#     "Role-Based Access Matrix": ("list",
#         '[{"Feature":str, "<Role 1>":"Full|Own only|View only|No", "<Role 2>": ..., ...}] - one row per major feature, '
#         'one column per user role (use EXACT role names from User Classes), 10+ rows'),
#     "Non-Functional Requirements": ("dict",
#         '{"Performance":[NFR], "Security":[NFR], "Usability":[NFR], "Reliability and Availability":[NFR], '
#         '"Scalability":[NFR], "Compliance and Privacy":[NFR], "Maintainability":[NFR]} where NFR = '
#         '{"ID":"NFR-PERF-001","Requirement":"The system shall ... (measurable)","Metric":str,"Target":str (number + unit),'
#         '"Verification Method":"Load test|Penetration test|Inspection|Demonstration|Analysis"}; 2+ per category'),
#     "External Interface Requirements": ("dict",
#         '{"User Interfaces":[str] (3+), "Software Interfaces":[{"System":str,"Purpose":str,"Protocol/Format":str,"Notes":str}] (3+), '
#         '"Communication Interfaces":[str] (2+), "Hardware Interfaces":[str] (1+)}'),
#     "Data Requirements": ("dict",
#         '{"Key Entities":[{"Entity":str,"Description":str,"Key Attributes":str,"Relationships":str}] (6+), '
#         '"Data Rules":[str] (4+), "Data Retention and Privacy":[str] (3+)}'),
#     "Indicative API Endpoints": ("list",
#         '[{"Method":"GET|POST|PUT|PATCH|DELETE","Endpoint":"/api/v1/...","Purpose":str,"Auth":"Public|Bearer (role)"}] - 12+ endpoints'),
#     "Requirements Traceability Matrix": ("list", "built automatically by the system"),
#     "Open Issues": ("list",
#         '[{"ID":"OI-001","Issue":str,"Impact":str,"Suggested Owner":str}] - 2+ genuine open decisions left by the source text'),
# }
# SRC_SECTIONS = list(SRC_SPEC.keys())


# def _spec_lines(spec, keys):
#     return "\n".join(f'- "{k}": {spec[k][1]}' for k in keys)


# # ======================================================================
# # 3. Prompt building
# # ======================================================================
# _RULES = """
# WRITING RULES (apply to everything you write):
# 1. Use ONLY the names, numbers, integrations and constraints that appear in the PROJECT BRIEF / SOURCE TEXT. Never contradict them.
# 2. You MAY add standard supporting requirements that any professional analyst would include (audit logging, rate limiting,
#    backups, consent, role-based access ...). Never invent clients, vendors, laws or statistics.
# 3. Every target must be measurable (number, %, time or count). If the source gives no number, propose a sensible one and append "(proposed)".
# 4. Never write "To be confirmed", "TBD", "N/A" or placeholders. If something is unknown, state a labelled assumption instead.
# 5. Be specific and unambiguous. Requirements use "shall". Avoid vague words (fast, easy, user-friendly, intuitive, robust,
#    seamless, efficient, etc.) unless they are quantified.
# 6. Use identical terminology everywhere (same role names, same feature names).
# 7. Return ONLY one valid JSON object. No markdown fences and no commentary.
# """


# def _source_block(brief, context):
#     return (
#         "PROJECT BRIEF (structured facts extracted from the client text):\n"
#         f"{json.dumps(brief, ensure_ascii=False, separators=(',', ':'))}\n\n"
#         f"SOURCE TEXT (verbatim from the client):\n{context}\n"
#     )


# def _section_prompt(task, label, project, keys, spec, brief, context, extra=""):
#     return f"""{_RULES}
# {_source_block(brief, context)}
# --- TASK-SPECIFIC PART ---
# You are a principal business/systems analyst writing the {label} for the project "{project.ProjectName}"
# (client: {project.ClientName}). The document must be complete, precise and ready for client sign-off.
# TASK: {task}
# {extra}
# Return a JSON object with EXACTLY these top-level keys, in this order: {_jd(keys)}
# Section formats:
# {_spec_lines(spec, keys)}
# """


# # ======================================================================
# # 4. Step A - structured brief
# # ======================================================================
# def _build_brief(project, context):
#     prompt = f"""You are a senior business analyst. Read the client text and extract EVERY fact into a structured brief.
# Keep all names, numbers, percentages, counts, prices, durations and technologies exactly as written. Do not invent facts.
# TASK: brief
# Project name: {project.ProjectName}
# Client: {project.ClientName}

# SOURCE TEXT:
# {context}

# Return ONLY a JSON object with these keys:
# {{
#  "project_name": str, "domain": str, "business_problem": str,
#  "current_state_facts": [str],
#  "target_users": [{{"role": str, "needs": str}}],
#  "features": [{{"name": str, "description": str, "priority": "High|Medium|Low"}}],
#  "business_goals": [{{"goal": str, "metric": str, "target": str}}],
#  "constraints": {{"budget": str, "timeline": str, "technology": str, "regulatory": str, "network": str, "other": str}},
#  "integrations": [str], "platforms": [str],
#  "in_scope": [str], "out_of_scope": [str],
#  "assumptions": [str], "risks_mentioned": [str], "numbers_and_facts": [str]
# }}
# Use "" or [] when the text says nothing. List every distinct feature mentioned (do not merge them)."""
#     brief = _ask_json(prompt, model=FAST_MODEL, max_tokens=4000)
#     brief.setdefault("features", [])
#     return brief


# # ======================================================================
# # 5. Document control + ID normalisation
# # ======================================================================
# def _doc_control(project, doc_type):
#     return {
#         "Project Name": project.ProjectName,
#         "Client": project.ClientName,
#         "Document Type": "Business Requirements Document" if doc_type == "BRD" else "Software Requirements Document",
#         "Version": "1.0",
#         "Status": "Draft for review",
#         "Author": "Business Analyst" if doc_type == "BRD" else "Systems Analyst",
#         "Date": str(datetime.now().date()),
#     }


# def _renumber(items, prefix):
#     """Rewrites IDs as PREFIX-001... (ID first). Returns {old_id: new_id}."""
#     mapping = {}
#     if not isinstance(items, list):
#         return mapping
#     for n, it in enumerate(items, 1):
#         if not isinstance(it, dict):
#             continue
#         new = f"{prefix}-{n:03d}"
#         old = str(it.get("ID", "")).strip()
#         if old:
#             mapping.setdefault(old, new)
#         items[n - 1] = {"ID": new, **{k: v for k, v in it.items() if k != "ID"}}
#     return mapping


# def _relabel(items, field, mapping):
#     if not mapping:
#         return
#     pattern = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)))
#     for it in _dicts(items):
#         val = it.get(field)
#         if isinstance(val, str):
#             it[field] = pattern.sub(lambda m: mapping[m.group(0)], val)
#         elif isinstance(val, list):
#             it[field] = [pattern.sub(lambda m: mapping[m.group(0)], x) if isinstance(x, str) else x for x in val]


# def _finalize_brd(c):
#     m_bo = _renumber(c.get("Business Objectives"), "BO")
#     m_br = _renumber(c.get("Business Requirements"), "BR")
#     _relabel(c.get("Business Requirements"), "Linked Objective", m_bo)
#     _relabel(c.get("Success Metrics / KPIs"), "Linked Objective", m_bo)
#     _relabel(c.get("Business Rules"), "Applies To", m_br)
#     for key, prefix in (("Business Rules", "BRL"), ("Assumptions", "AS"), ("Dependencies", "DEP"),
#                         ("Success Metrics / KPIs", "KPI"), ("Risks and Mitigations", "RSK")):
#         _renumber(c.get(key), prefix)


# def _brd_ids(brd, section, prefix):
#     return [str(i.get("ID")) for i in _dicts(brd.get(section))]


# def _finalize_src_factory(brd):
#     br_ids = set(_brd_ids(brd, "Business Requirements", "BR"))
#     br_text = {str(b.get("ID")): _flat(b.get("Requirement")) for b in _dicts(brd.get("Business Requirements"))}

#     def finalize(c):
#         frs = c.get("Functional Requirements")
#         _renumber(frs, "FR")
#         for fr in _dicts(frs):
#             rel = fr.get("Related BR")
#             if isinstance(rel, str):
#                 rel = re.findall(r"BR-\d+", rel)
#             rel = [r for r in (rel or []) if r in br_ids]
#             fr["Related BR"] = rel
#         for cat, items in (c.get("Non-Functional Requirements") or {}).items() if isinstance(
#                 c.get("Non-Functional Requirements"), dict) else []:
#             code = re.sub(r"[^A-Z]", "", cat.upper())[:4] or "GEN"
#             _renumber(items, f"NFR-{code}")
#         _renumber(c.get("Open Issues"), "OI")
#         # Requirements Traceability Matrix (built from the data, never by the AI)
#         matrix = []
#         for br_id in sorted(br_ids):
#             linked = [fr["ID"] for fr in _dicts(frs) if br_id in (fr.get("Related BR") or [])]
#             text = br_text.get(br_id, "")
#             matrix.append({
#                 "Business Requirement": br_id,
#                 "Description": (text[:110] + "...") if len(text) > 110 else text,
#                 "Functional Requirements": ", ".join(linked) if linked else "NOT COVERED",
#             })
#         c["Requirements Traceability Matrix"] = matrix
#         # keep the canonical section order
#         ordered = {k: c[k] for k in ["Document Control"] + SRC_SECTIONS if k in c}
#         c.clear()
#         c.update(ordered)

#     return finalize


# # ======================================================================
# # 6. Generation
# # ======================================================================
# def _generate_brd(project, brief, context):
#     content = {"Document Control": _doc_control(project, "BRD")}
#     features = len(brief.get("features") or [])
#     lo, hi = max(8, min(features, 14)), max(10, min(features + 2, 16))

#     task, keys = BRD_PARTS[0][0], BRD_PARTS[0][1]
#     part_a = _ask_json(_section_prompt(task, "Business Requirements Document", project, keys, BRD_SPEC, brief, context))
#     for k, v in _pick(part_a, keys).items():
#         content[k] = _coerce(v, BRD_SPEC[k][0])

#     objectives = _jd(content.get("Business Objectives", []), ensure_ascii=False)
#     extra_b = (
#         f"Objectives already defined (link to them with 'Linked Objective'):\n{objectives}\n"
#         f"Write between {lo} and {hi} Business Requirements. Cover EVERY feature in the brief (merge only tiny ones), plus "
#         "supporting needs such as notifications, reporting, security/audit and administration where relevant. "
#         "Every objective must be linked by at least one requirement."
#     )
#     extra_c = "Use the budget/timeline constraints from the brief for the milestones."

#     def run(part, extra):
#         task_id, part_keys = part
#         return part, _ask_json(_section_prompt(task_id, "Business Requirements Document", project, part_keys,
#                                                BRD_SPEC, brief, context, extra))

#     with ThreadPoolExecutor(max_workers=2) as pool:
#         futures = [pool.submit(run, BRD_PARTS[1], extra_b), pool.submit(run, BRD_PARTS[2], extra_c)]
#         results = [f.result() for f in futures]
#     for (task_id, part_keys), data in results:
#         for k, v in _pick(data, part_keys).items():
#             content[k] = _coerce(v, BRD_SPEC[k][0])

#     ordered = {k: content[k] for k in ["Document Control"] + BRD_SECTIONS if k in content}
#     return ordered


# def _generate_src(project, brief, context, brd):
#     br_list = [{"ID": b.get("ID"), "Requirement": b.get("Requirement"), "Priority": b.get("Priority")}
#                for b in _dicts(brd.get("Business Requirements"))]
#     br_json = _jd(br_list, ensure_ascii=False)
#     brd_digest = _jd({k: brd.get(k) for k in ("Business Objectives", "Scope", "Stakeholders",
#                                                      "Business Rules", "Constraints") if k in brd}, ensure_ascii=False)
#     label = "Software Requirements Document"
#     content = {"Document Control": _doc_control(project, "SRC")}

#     # ---- wave 1 (independent calls, run in parallel)
#     def intro():
#         keys = ["Introduction", "Overall Description"]
#         extra = f"Approved BRD digest (stay consistent with it):\n{brd_digest}\nBusiness requirements:\n{br_json}"
#         return "intro", _ask_json(_section_prompt("src_intro", label, project, keys, SRC_SPEC, brief, context, extra))

#     def nfr():
#         keys = ["Non-Functional Requirements"]
#         extra = f"Constraints and objectives from the BRD:\n{brd_digest}"
#         return "nfr", _ask_json(_section_prompt("src_nfr", label, project, keys, SRC_SPEC, brief, context, extra))

#     def interfaces():
#         keys = ["External Interface Requirements", "Data Requirements", "Indicative API Endpoints"]
#         extra = f"Business requirements to support:\n{br_json}"
#         return "ifc", _ask_json(_section_prompt("src_interfaces", label, project, keys, SRC_SPEC, brief, context, extra))

#     def plan():
#         prompt = f"""You are a systems analyst. Group the business requirements into 5-8 cohesive functional MODULES for the SRC
# of "{project.ProjectName}". Every BR id must appear in at least one module. Add cross-cutting modules (e.g. Authentication and
# Access Control, Notifications, Administration and Reporting) when the requirements need them.
# TASK: src_plan
# Business requirements:
# {br_json}
# PROJECT BRIEF:
# {_jd(brief, ensure_ascii=False)}
# Return ONLY JSON: {{"modules":[{{"Module":str,"Summary":str,"Covers BR":["BR-001"],"Target FR Count":int (3-5)}}]}}"""
#         return "plan", _ask_json(prompt, max_tokens=4000)

#     with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
#         results = dict(f.result() for f in [pool.submit(fn) for fn in (intro, nfr, interfaces, plan)])

#     for k, v in _pick(results["intro"], ["Introduction", "Overall Description"]).items():
#         content[k] = _coerce(v, "dict")
#     for k, v in _pick(results["nfr"], ["Non-Functional Requirements"]).items():
#         content[k] = _coerce(v, "dict")
#     for k, v in _pick(results["ifc"], ["External Interface Requirements", "Data Requirements",
#                                        "Indicative API Endpoints"]).items():
#         content[k] = _coerce(v, SRC_SPEC[k][0])

#     # ---- modules (make sure every BR is covered)
#     modules = [m for m in _dicts(_coerce(results["plan"].get("modules"), "list")) if m.get("Module")]
#     all_ids = [b["ID"] for b in br_list if b.get("ID")]
#     covered = {r for m in modules for r in (m.get("Covers BR") or [])}
#     missing = [i for i in all_ids if i not in covered]
#     if missing or not modules:
#         modules.append({"Module": "General and Supporting Capabilities",
#                         "Summary": "Remaining business requirements and supporting functions",
#                         "Covers BR": missing or all_ids, "Target FR Count": 3})

#     # ---- wave 2: functional requirements per module (parallel)
#     roles = [r.get("Role") for r in _dicts((content.get("Overall Description") or {}).get("User Classes and Characteristics"))]
#     module_names = [m["Module"] for m in modules]

#     def fr_for(module):
#         covers = [b for b in br_list if b.get("ID") in (module.get("Covers BR") or [])]
#         try:
#             target = int(module.get("Target FR Count") or 3)
#         except (TypeError, ValueError):
#             target = 3
#         lo, hi = max(3, min(target, 5)), max(4, min(target, 5) + 2)
#         extra = (
#             f'MODULE: "{module["Module"]}" - {module.get("Summary", "")}\n'
#             f"Other modules (do not duplicate their functions): {_jd([n for n in module_names if n != module['Module']])}\n"
#             f"User roles available: {_jd(roles)}\n"
#             f"Business requirements this module must satisfy:\n{_jd(covers, ensure_ascii=False)}\n"
#             f"Write {lo} to {hi} functional requirements. Each one is atomic and testable and covers normal flow, validation, "
#             "error handling and a negative case. Set 'Module' to the module name and 'Related BR' to the BR ids it satisfies "
#             "(only ids listed above)."
#         )
#         prompt = _section_prompt("src_fr", label, project, ["Functional Requirements"], SRC_SPEC, brief, context, extra)
#         data = _ask_json(prompt)
#         items = _dicts(_coerce(_pick(data, ["Functional Requirements"]).get("Functional Requirements", []), "list"))
#         for it in items:
#             it.setdefault("Module", module["Module"])
#             if not it.get("Related BR"):
#                 it["Related BR"] = module.get("Covers BR") or []
#         return items

#     with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
#         fr_lists = list(pool.map(fr_for, modules))
#     content["Functional Requirements"] = [fr for lst in fr_lists for fr in lst]

#     # ---- wave 3: access matrix + open issues (parallel)
#     fr_titles = [f"{fr.get('Module')}: {fr.get('Title')}" for fr in content["Functional Requirements"]]

#     def matrix():
#         extra = (f"User roles (use EXACTLY these as column names): {_jd(roles)}\n"
#                  f"Functional requirement titles to cover:\n{_jd(fr_titles)}")
#         return "matrix", _ask_json(_section_prompt("src_matrix", label, project, ["Role-Based Access Matrix"],
#                                                    SRC_SPEC, brief, context, extra), max_tokens=8000)

#     def issues():
#         extra = f"Assumptions in the BRD:\n{_jd(brd.get('Assumptions', []), ensure_ascii=False)}"
#         return "issues", _ask_json(_section_prompt("src_open_issues", label, project, ["Open Issues"],
#                                                    SRC_SPEC, brief, context, extra), max_tokens=3000)

#     with ThreadPoolExecutor(max_workers=2) as pool:
#         res3 = dict(f.result() for f in [pool.submit(matrix), pool.submit(issues)])
#     for name, key in (("matrix", "Role-Based Access Matrix"), ("issues", "Open Issues")):
#         content[key] = _coerce(_pick(res3[name], [key]).get(key, []), "list")

#     return content


# # ======================================================================
# # 7. Scoring - 100-point rubric computed in code (repeatable, free)
# # ======================================================================
# PLACEHOLDER_RE = re.compile(r"\b(to be confirmed|tbd|tbc|n/a|lorem ipsum)\b|<\s*>", re.I)
# VAGUE_RE = re.compile(r"\b(user[- ]friendly|intuitive|robust|seamless(ly)?|easy to use|fast|quickly|efficient(ly)?|etc\.)\b", re.I)
# LEVELS = {"high", "medium", "low"}


# class _Check:
#     def __init__(self):
#         self.parts, self.issues = [], []

#     def add(self, weight, frac, issues=None):
#         frac = max(0.0, min(1.0, frac))
#         self.parts.append((weight, frac))
#         if frac < 1 and issues:
#             self.issues.extend(issues if isinstance(issues, list) else [issues])

#     @property
#     def score(self):
#         total = sum(w for w, _ in self.parts) or 1
#         return round(100 * sum(w * f for w, f in self.parts) / total)


# def _issue(section, msg, kind="fix", idx=None, need=None):
#     return {"section": section, "kind": kind, "idx": idx, "need": need, "msg": msg}


# def _count_check(ck, weight, section, items, minimum, label):
#     n = len(items)
#     ck.add(weight, n / minimum if minimum else 1,
#            _issue(section, f"Only {n} {label}; at least {minimum} are required.", "add", need=minimum - n))


# def _item_check(ck, weight, section, items, predicate, msg_fn, cap=10):
#     if not items:
#         ck.add(weight, 0)
#         return
#     bad = [(i, it) for i, it in enumerate(items) if not predicate(it)]
#     ck.add(weight, 1 - len(bad) / len(items),
#            [_issue(section, msg_fn(it), "fix", idx=i) for i, it in bad[:cap]])


# def _placeholder_check(ck, weight, content, sections):
#     text = _flat({k: content.get(k) for k in sections})
#     hits = len(PLACEHOLDER_RE.findall(text))
#     ck.add(weight, 1 - max(0, hits - 2) / 6,
#            _issue("Document", f"{hits} placeholders such as 'To be confirmed'/'TBD'/'N/A' found. Replace each with a concrete "
#                   "statement or a labelled assumption.", "doc"))


# def _score_brd(c, brief):
#     ck = _Check()
#     missing = [s for s in BRD_SECTIONS if not c.get(s)]
#     ck.add(10, 1 - len(missing) / len(BRD_SECTIONS), [_issue(s, "Section is missing or empty.", "missing") for s in missing])

#     es = c.get("Executive Summary") or ""
#     paras = [p for p in _flat(es).split("\n") if p.strip()]
#     ck.add(5, min(1, _words(es) / 150, len(paras) / 3),
#            _issue("Executive Summary", "Needs 3 paragraphs and 160-260 words: need, solution/value, scope+timeline+budget."))

#     bg = c.get("Business Background and Problem Statement") or {}
#     ok = [_words(bg.get("Current Situation")) >= 40, _words(bg.get("Problem Statement")) >= 40,
#           len(bg.get("Business Impact") or []) >= 3 and _has_digit(bg.get("Business Impact"))]
#     ck.add(5, sum(ok) / 3, _issue("Business Background and Problem Statement",
#            "Current Situation and Problem Statement need 60+ words each; Business Impact needs 4+ bullets with numbers."))

#     objs = _dicts(c.get("Business Objectives"))
#     _count_check(ck, 4, "Business Objectives", objs, 4, "business objectives")
#     _item_check(ck, 6, "Business Objectives", objs,
#                 lambda o: all(o.get(k) for k in ("Objective", "Measure", "Target", "Timeframe")) and _has_digit(o.get("Target")),
#                 lambda o: f"{o.get('ID')}: must be SMART - Measure, numeric Target and Timeframe are all required.")

#     sol = c.get("Proposed Solution") or {}
#     ck.add(5, (min(1, len(sol.get("Key Capabilities") or []) / 6) + min(1, len(sol.get("Expected Benefits") or []) / 4)
#                + min(1, _words(sol.get("Overview")) / 40)) / 3,
#            _issue("Proposed Solution", "Needs an overview (60+ words), 7+ key capabilities and 5+ expected benefits."))

#     scope = c.get("Scope") or {}
#     ck.add(5, (min(1, len(scope.get("In Scope") or []) / 8) + min(1, len(scope.get("Out of Scope") or []) / 4)) / 2,
#            _issue("Scope", "Needs 8+ in-scope items and 4+ out-of-scope items."))

#     sh = _dicts(c.get("Stakeholders"))
#     _count_check(ck, 2, "Stakeholders", sh, 6, "stakeholders")
#     _item_check(ck, 3, "Stakeholders", sh,
#                 lambda s: all(s.get(k) for k in ("Role", "Responsibilities", "Interest", "Influence")),
#                 lambda s: f"Stakeholder '{s.get('Role')}' has empty fields.")

#     brs = _dicts(c.get("Business Requirements"))
#     bo_ids = {str(o.get("ID")) for o in objs}
#     target_br = max(8, min(len(brief.get("features") or []), 14))
#     _count_check(ck, 6, "Business Requirements", brs, target_br, "business requirements")
#     _item_check(ck, 9, "Business Requirements", brs,
#                 lambda b: b.get("Requirement") and str(b.get("Priority", "")).lower() in LEVELS
#                 and _words(b.get("Rationale")) >= 10 and set(re.findall(r"BO-\d+", _flat(b.get("Linked Objective")))) & bo_ids,
#                 lambda b: f"{b.get('ID')}: needs Requirement, Priority (High/Medium/Low), a 15+ word Rationale and a valid Linked Objective.")
#     linked = set(re.findall(r"BO-\d+", _flat([b.get("Linked Objective") for b in brs])))
#     ck.add(3, len(bo_ids & linked) / len(bo_ids) if bo_ids else 0,
#            _issue("Business Requirements", "Every business objective must be linked from at least one business requirement.",
#                   "add", need=max(1, len(bo_ids - linked))))

#     rules = _dicts(c.get("Business Rules"))
#     _count_check(ck, 3, "Business Rules", rules, 6, "business rules")
#     _item_check(ck, 2, "Business Rules", rules, lambda r: r.get("Rule") and r.get("Applies To"),
#                 lambda r: f"{r.get('ID')}: Rule and Applies To are required.")

#     for sec, n in (("Assumptions", 4), ("Dependencies", 4), ("Constraints", 4)):
#         _count_check(ck, 1.5, sec, _dicts(c.get(sec)), n, sec.lower())

#     kpis = _dicts(c.get("Success Metrics / KPIs"))
#     _count_check(ck, 4, "Success Metrics / KPIs", kpis, 6, "KPIs")
#     _item_check(ck, 5, "Success Metrics / KPIs", kpis,
#                 lambda k: all(k.get(x) for x in ("KPI", "Baseline", "Target", "Timeframe")) and _has_digit(k.get("Target")),
#                 lambda k: f"{k.get('ID')}: Baseline, numeric Target and Timeframe are required.")

#     risks = _dicts(c.get("Risks and Mitigations"))
#     _count_check(ck, 4, "Risks and Mitigations", risks, 7, "risks")
#     _item_check(ck, 5, "Risks and Mitigations", risks,
#                 lambda r: str(r.get("Impact", "")).lower() in LEVELS and str(r.get("Probability", "")).lower() in LEVELS
#                 and _words(r.get("Mitigation")) >= 8 and r.get("Owner") and r.get("Category"),
#                 lambda r: f"{r.get('ID')}: Category, Impact, Probability, Owner and an 10+ word Mitigation are required.")
#     cats = {str(r.get("Category", "")).lower() for r in risks}
#     ck.add(2, min(1, len(cats) / 3), _issue("Risks and Mitigations", "Risks must span at least 3 categories (incl. compliance/security)."))

#     ms = _dicts(c.get("Timeline and Milestones"))
#     _count_check(ck, 3, "Timeline and Milestones", ms, 5, "milestones")
#     _count_check(ck, 3, "Glossary", _dicts(c.get("Glossary")), 8, "glossary terms")
#     _placeholder_check(ck, 5, c, BRD_SECTIONS)
#     return ck.score, ck.issues


# def _score_src(c, brief, brd):
#     ck = _Check()
#     missing = [s for s in SRC_SECTIONS if not c.get(s)]
#     ck.add(8, 1 - len(missing) / len(SRC_SECTIONS), [_issue(s, "Section is missing or empty.", "missing")
#                                                       for s in missing if s != "Requirements Traceability Matrix"])

#     intro = c.get("Introduction") or {}
#     parts = [_words(intro.get("Purpose")) >= 30, _words(intro.get("Scope")) >= 35, _words(intro.get("Intended Audience")) >= 15,
#              len(_dicts(intro.get("Definitions, Acronyms and Abbreviations"))) >= 8, len(intro.get("References") or []) >= 3,
#              bool(intro.get("Document Conventions"))]
#     ck.add(5, sum(parts) / len(parts), _issue("Introduction", "Needs Purpose (40+ words), Scope (50+), Audience (25+), 8+ definitions, "
#                                                            "3+ references and Document Conventions."))

#     od = c.get("Overall Description") or {}
#     uc = _dicts(od.get("User Classes and Characteristics"))
#     parts = [_words(od.get("Product Perspective")) >= 35, len(od.get("Product Functions Summary") or []) >= 6, len(uc) >= 4,
#              all(all(u.get(k) for k in ("Role", "Description", "Key Needs", "Access Level")) for u in uc) if uc else False,
#              len(od.get("Operating Environment") or []) >= 2, len(od.get("Design and Implementation Constraints") or []) >= 3,
#              len(od.get("Assumptions and Dependencies") or []) >= 3]
#     ck.add(6, sum(parts) / len(parts), _issue("Overall Description", "Needs Product Perspective (50+ words), 8+ functions, 4+ fully "
#                                                                     "described user classes, environment, constraints, assumptions."))

#     frs = _dicts(c.get("Functional Requirements"))
#     brs = _dicts(brd.get("Business Requirements"))
#     br_ids = {str(b.get("ID")) for b in brs}
#     min_fr = max(12, len(brs) + 2)
#     _count_check(ck, 8, "Functional Requirements", frs, min_fr, "functional requirements")
#     _item_check(ck, 10, "Functional Requirements", frs,
#                 lambda f: all(f.get(k) for k in ("Module", "Title", "Description", "Priority", "Actors", "Preconditions",
#                                                  "Input", "Process", "Output"))
#                 and "shall" in _flat(f.get("Description")).lower() and str(f.get("Priority", "")).lower() in LEVELS,
#                 lambda f: f"{f.get('ID')}: missing fields - needs Module, Title, 'shall' Description, Priority, Actors, "
#                           "Preconditions, Input, Process, Output.")
#     _item_check(ck, 14, "Functional Requirements", frs,
#                 lambda f: len(f.get("Acceptance Criteria") or []) >= 3 and len(f.get("Error Handling") or []) >= 1
#                 and len(f.get("Validations and Business Rules") or []) >= 1,
#                 lambda f: f"{f.get('ID')}: needs 3+ Given/When/Then acceptance criteria (incl. a negative case), 1+ error handling "
#                           "and 1+ validation rule.")
#     _item_check(ck, 4, "Functional Requirements", frs,
#                 lambda f: _has_digit(f.get("Acceptance Criteria")) or _has_digit(f.get("Validations and Business Rules")),
#                 lambda f: f"{f.get('ID')}: add at least one measurable criterion or validation limit (number/length/time).")
#     _item_check(ck, 4, "Functional Requirements", frs, lambda f: not VAGUE_RE.search(_flat(f.get("Description"))),
#                 lambda f: f"{f.get('ID')}: Description uses vague wording - quantify it or rewrite it.")
#     covered = set()
#     for f in frs:
#         covered |= set(f.get("Related BR") or [])
#     uncovered = sorted(br_ids - covered)
#     ck.add(10, len(covered & br_ids) / len(br_ids) if br_ids else 0,
#            _issue("Functional Requirements", "Business requirements with NO functional requirement: " + ", ".join(uncovered) +
#                   ". Add functional requirements that satisfy each one (set Related BR).", "add", need=len(uncovered)))
#     _item_check(ck, 3, "Functional Requirements", frs, lambda f: bool(f.get("Related BR")),
#                 lambda f: f"{f.get('ID')}: Related BR must reference a valid business requirement id.")

#     roles = [str(u.get("Role")) for u in uc]
#     matrix = _dicts(c.get("Role-Based Access Matrix"))
#     _count_check(ck, 2, "Role-Based Access Matrix", matrix, 10, "access-matrix rows")
#     _item_check(ck, 3, "Role-Based Access Matrix", matrix,
#                 lambda r: all(role in r for role in roles) and "Feature" in r,
#                 lambda r: f"Row '{r.get('Feature')}' must have a column for every role: {roles}.")

#     nfr = c.get("Non-Functional Requirements") if isinstance(c.get("Non-Functional Requirements"), dict) else {}
#     all_nfr = [i for cat in nfr.values() for i in _dicts(cat)]
#     ck.add(4, min(1, len([k for k, v in nfr.items() if _dicts(v)]) / 7),
#            _issue("Non-Functional Requirements", "Needs 7 categories: Performance, Security, Usability, Reliability and Availability, "
#                                                  "Scalability, Compliance and Privacy, Maintainability."))
#     _count_check(ck, 3, "Non-Functional Requirements", all_nfr, 16, "NFRs in total")
#     ck.add(6, (sum(1 for n in all_nfr if n.get("Metric") and _has_digit(n.get("Target")) and n.get("Verification Method"))
#                / len(all_nfr)) if all_nfr else 0,
#            _issue("Non-Functional Requirements", "Every NFR needs a Metric, a numeric Target (with unit) and a Verification Method."))
#     ck.add(3, (sum(1 for n in all_nfr if not VAGUE_RE.search(_flat(n.get("Requirement")))) / len(all_nfr)) if all_nfr else 0,
#            _issue("Non-Functional Requirements", "Remove vague words (fast, robust, intuitive...) - state measurable requirements."))

#     ifc = c.get("External Interface Requirements") or {}
#     sw = _dicts(ifc.get("Software Interfaces"))
#     parts = [len(ifc.get("User Interfaces") or []) >= 3, len(sw) >= 3,
#              all(all(s.get(k) for k in ("System", "Purpose", "Protocol/Format", "Notes")) for s in sw) if sw else False,
#              len(ifc.get("Communication Interfaces") or []) >= 2, len(ifc.get("Hardware Interfaces") or []) >= 1]
#     ck.add(5, sum(parts) / len(parts), _issue("External Interface Requirements",
#            "Needs 3+ user interfaces, 3+ fully described software interfaces, 2+ communication and 1+ hardware interface."))

#     dr = c.get("Data Requirements") or {}
#     ents = _dicts(dr.get("Key Entities"))
#     parts = [len(ents) >= 6, all(all(e.get(k) for k in ("Entity", "Description", "Key Attributes", "Relationships")) for e in ents)
#              if ents else False, len(dr.get("Data Rules") or []) >= 4, len(dr.get("Data Retention and Privacy") or []) >= 3]
#     ck.add(5, sum(parts) / len(parts), _issue("Data Requirements",
#            "Needs 6+ fully described entities, 4+ data rules and 3+ retention/privacy rules."))

#     api = _dicts(c.get("Indicative API Endpoints"))
#     _count_check(ck, 3, "Indicative API Endpoints", api, 12, "API endpoints")
#     _item_check(ck, 1, "Indicative API Endpoints", api, lambda a: all(a.get(k) for k in ("Method", "Endpoint", "Purpose", "Auth")),
#                 lambda a: f"Endpoint {a.get('Endpoint')}: all four fields are required.")
#     _count_check(ck, 1, "Open Issues", _dicts(c.get("Open Issues")), 2, "open issues")
#     _placeholder_check(ck, 5, c, SRC_SECTIONS)
#     return ck.score, ck.issues


# # ======================================================================
# # 8. AI reviewer (second opinion on clarity, testability, consistency)
# # ======================================================================
# def _llm_review(doc_type, content, model=None):
#     label = "Business Requirements Document" if doc_type == "BRD" else "Software Requirements Document"
#     prompt = f"""You are a strict requirements-quality auditor (IEEE 29148 / BABOK). Review this {label}.
# TASK: review
# Score each dimension from 0 to 20. Be strict: 18-20 means genuinely excellent with nothing important to improve.
# Dimensions: completeness, clarity (unambiguous wording), testability (measurable, verifiable), consistency (terms, ids, numbers agree
# across sections), traceability (objectives -> BR -> FR, KPIs, rules).
# List the most important problems (max 8) as issues. Each issue: "section" (exact top-level section name), "item_id" (e.g. "FR-004" or
# "" when the whole section is affected), "problem", "fix".
# Return ONLY JSON: {{"completeness":int,"clarity":int,"testability":int,"consistency":int,"traceability":int,
# "issues":[{{"section":str,"item_id":str,"problem":str,"fix":str}}]}}

# DOCUMENT:
# {_jd(content, ensure_ascii=False)}"""
#     try:
#         data = _ask_json(prompt, model=model or REVIEW_MODEL, max_tokens=3000, temperature=0)
#         dims = ("completeness", "clarity", "testability", "consistency", "traceability")
#         score = sum(max(0, min(20, int(data.get(d, 0)))) for d in dims)
#         issues = []
#         for it in data.get("issues") or []:
#             if isinstance(it, dict) and it.get("section"):
#                 issues.append({"section": it["section"], "kind": "review", "idx": None, "item_id": it.get("item_id") or "",
#                                "need": None, "msg": f"{it.get('problem', '')} -> {it.get('fix', '')}"})
#         return score, issues
#     except Exception as exc:  # noqa: BLE001
#         logger.warning("AI review skipped: %s", exc)
#         return None, []


# # ======================================================================
# # 9. Revision step - only the weak parts are rewritten
# # ======================================================================
# CHUNK = 6


# def _brief_short(brief):
#     return _jd(brief, ensure_ascii=False)


# def _revise_prompt(doc_type, section, spec_text, brief, body, issues_text, mode):
#     label = "BRD" if doc_type == "BRD" else "SRC"
#     return f"""You are a principal analyst improving one section of a {label}.
# TASK: revise
# {_RULES}
# PROJECT BRIEF: {_brief_short(brief)}
# SECTION: "{section}"
# REQUIRED FORMAT: {spec_text}
# PROBLEMS TO FIX:
# {issues_text}
# {body}
# """


# def _find_index(items, item_id):
#     for i, it in enumerate(items):
#         if isinstance(it, dict) and str(it.get("ID")) == str(item_id):
#             return i
#     return None


# def _revise_section(doc_type, content, section, issues, brief, spec, extra_context=""):
#     """Returns a callable result: (section, new_value) - runs inside a thread."""
#     spec_type, spec_text = spec.get(section, ("str", ""))
#     current = content.get(section)
#     issues_text = "\n".join(f"- {i['msg']}" for i in issues)

#     # whole section missing -> generate it
#     if not current or any(i["kind"] == "missing" for i in issues):
#         prompt = _revise_prompt(doc_type, section, spec_text, brief, extra_context,
#                                 issues_text or "Section is missing.", "missing") + \
#             f'\nReturn JSON: {{"{section}": <section content>}}'
#         data = _ask_json(prompt)
#         return section, _coerce(_pick(data, [section]).get(section), spec_type)

#     if isinstance(current, list):
#         new_list = list(current)
#         # (a) add missing items
#         need = max((i["need"] or 0 for i in issues if i["kind"] == "add"), default=0)
#         if need > 0:
#             existing = [_flat(it)[:80] for it in current]
#             prompt = _revise_prompt(doc_type, section, spec_text, brief, extra_context +
#                                     f"\nEXISTING ITEMS (do not repeat): {_jd(existing)}", issues_text, "add") + \
#                 f'\nReturn JSON: {{"items": [ ... at least {need + 1} NEW items in the required format ... ]}}'
#             data = _ask_json(prompt)
#             new_items = _dicts(_coerce(data.get("items"), "list"))
#             new_list.extend(new_items)
#         # (b) fix specific items (chunked)
#         targets = {}
#         for i in issues:
#             if i["kind"] in ("fix", "review"):
#                 idx = i["idx"]
#                 if idx is None and i.get("item_id"):
#                     idx = _find_index(current, i["item_id"])
#                 if idx is not None and 0 <= idx < len(current):
#                     targets.setdefault(idx, []).append(i["msg"])
#         idxs = sorted(targets)
#         chunks = [idxs[n:n + CHUNK] for n in range(0, len(idxs), CHUNK)][:3]
#         for chunk in chunks:
#             body = "CURRENT ITEMS:\n" + _jd([current[i] for i in chunk], ensure_ascii=False)
#             notes = "\n".join(f"- item {n + 1}: " + " | ".join(targets[i]) for n, i in enumerate(chunk))
#             prompt = _revise_prompt(doc_type, section, spec_text, brief, body, notes, "fix") + \
#                 f'\nReturn JSON: {{"items": [ exactly {len(chunk)} improved items, same order, same IDs ]}}'
#             data = _ask_json(prompt)
#             fixed = _dicts(_coerce(data.get("items"), "list"))
#             if len(fixed) == len(chunk):
#                 for i, item in zip(chunk, fixed):
#                     new_list[i] = item
#         return section, new_list

#     # dict / string section -> rewrite it whole
#     body = "CURRENT CONTENT:\n" + _jd(current, ensure_ascii=False)
#     prompt = _revise_prompt(doc_type, section, spec_text, brief, body, issues_text, "fix") + \
#         f'\nReturn JSON: {{"{section}": <complete improved section in the required format>}}'
#     data = _ask_json(prompt)
#     return section, _coerce(_pick(data, [section]).get(section), spec_type)


# def _apply_revisions(doc_type, content, issues, brief, spec, extra_context=""):
#     by_section = {}
#     for i in issues:
#         if i["section"] in spec:
#             by_section.setdefault(i["section"], []).append(i)
#     if not by_section:
#         return False
#     jobs = list(by_section.items())[:8]

#     def run(job):
#         section, iss = job
#         try:
#             return _revise_section(doc_type, content, section, iss, brief, spec, extra_context)
#         except Exception as exc:  # noqa: BLE001
#             logger.warning("Revision of '%s' failed: %s", section, exc)
#             return section, None

#     with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
#         for section, value in pool.map(run, jobs):
#             if value:
#                 content[section] = value
#     return True


# # ======================================================================
# # 10. Quality loop
# # ======================================================================
# def _improve(doc_type, content, brief, finalize, score_fn, spec, extra_context=""):
#     history = []
#     final, det, llm = 0, 0, None
#     for round_no in range(MAX_ROUNDS + 1):
#         finalize(content)
#         det, issues = score_fn(content)
#         llm, llm_issues = None, []
#         if det >= TARGET_SCORE and LLM_REVIEW:
#             # In the last round nothing is rewritten after the review, so it only feeds the report:
#             # use the cheap model there. Earlier rounds drive real rewrites -> keep the strong reviewer.
#             llm, llm_issues = _llm_review(
#                 doc_type, content, model=REPORT_REVIEW_MODEL if round_no == MAX_ROUNDS else REVIEW_MODEL)
#         final = det if llm is None else round(0.6 * det + 0.4 * llm)
#         # a document only passes when it scores >= target AND has no structural gaps
#         # (missing sections / missing items / placeholders) and at most 2 broken items
#         blocking = [i for i in issues if i["kind"] in ("missing", "add", "doc")]
#         broken = [i for i in issues if i["kind"] == "fix"]
#         passed = det >= TARGET_SCORE and final >= TARGET_SCORE and not blocking and len(broken) <= 2
#         if det >= TARGET_SCORE and not passed:
#             final = min(final, TARGET_SCORE - 1)  # never report a passing score while gaps remain
#         history.append({"round": round_no, "rule_score": det, "ai_review_score": llm, "score": final})
#         logger.info("%s round %s: rules=%s ai=%s final=%s", doc_type, round_no, det, llm, final)
#         if passed or round_no == MAX_ROUNDS:
#             remaining = [] if passed else (issues + llm_issues)
#             break
#         if not _apply_revisions(doc_type, content, issues + llm_issues, brief, spec, extra_context):
#             remaining = issues + llm_issues
#             break
#     report = {
#         "score": final, "rule_score": det, "ai_review_score": llm, "target": TARGET_SCORE,
#         "passed": passed,
#         "rounds": history,
#         "remaining_issues": [f"{i['section']}: {i['msg']}" for i in remaining[:10]],
#     }
#     return content, report


# def generate_quality_documents(project, context):
#     brief = _build_brief(project, context)
#     brd = _generate_brd(project, brief, context)
#     brd, brd_report = _improve(
#         "BRD", brd, brief, _finalize_brd, lambda c: _score_brd(c, brief), BRD_SPEC)

#     src = _generate_src(project, brief, context, brd)
#     br_ctx = "BUSINESS REQUIREMENTS (valid ids for 'Related BR'):\n" + _jd(
#         [{"ID": b.get("ID"), "Requirement": b.get("Requirement")} for b in _dicts(brd.get("Business Requirements"))],
#         ensure_ascii=False)
#     src, src_report = _improve(
#         "SRC", src, brief, _finalize_src_factory(brd), lambda c: _score_src(c, brief, brd), SRC_SPEC, br_ctx)
#     return brd, src, {"BRD": brd_report, "SRC": src_report}


# # ======================================================================
# # 11. Diagrams (unchanged behaviour)
# # ======================================================================
# def generate_diagrams(project, context):
#     """Generate Mermaid / System / ERD diagrams and save them for the project."""
#     from services_v2 import openai_text_response, format_mermaid_syntax

#     for diagram_type, template in PROMPT_TEMPLATES.items():
#         prompt = template.format(
#             project_title=project.ProjectName,
#             project_description=context,
#             database_schema="Derive the database schema from the project details above."
#         )
#         try:
#             raw = openai_text_response(prompt, temperature=0.2)  # plain text, NOT JSON mode
#             if diagram_type == "Mermaid Diagram":
#                 data = format_mermaid_syntax(raw)
#             else:
#                 data = raw.strip()
#                 data = re.sub(r"^```(?:plantuml)?\s*", "", data, flags=re.IGNORECASE)
#                 data = re.sub(r"\s*```$", "", data).strip()
#                 if not data.lower().startswith("@startuml"):
#                     data = "@startuml\n" + data
#                 if not data.lower().endswith("@enduml"):
#                     data = data + "\n@enduml"
#         except Exception as e:  # noqa: BLE001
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


# # ======================================================================
# # 12. Database helpers
# # ======================================================================
# def _save_document(project, doc_type, content):
#     Documentation.query.filter_by(
#         ProjectID=project.ProjectID, DocumentType=doc_type
#     ).delete(synchronize_session=False)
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
#     """Store the user's requirement message in the project conversation."""
#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     if conversation:
#         qa_list = list((conversation.conversation_data or {}).get("conversation") or [])
#     else:
#         qa_list = []
#         conversation = Conversation(project_id=project_id, conversation_data={"conversation": []})
#         db.session.add(conversation)
#     # never store the same requirement text twice (re-submits would otherwise grow every later prompt)
#     if not any(qa.get("Q") == "User requirement message" and (qa.get("A") or "").strip() == message
#                for qa in qa_list):
#         qa_list.append({"Q": "User requirement message", "A": message})
#     data = dict(conversation.conversation_data or {})   # keep other keys such as doc_meta
#     data["conversation"] = qa_list
#     conversation.conversation_data = data
#     db.session.commit()


# def _safe_name(text):
#     return re.sub(r"[^A-Za-z0-9_-]+", "_", text or "project").strip("_") or "project"


# def _clean_doc_type(doc_type):
#     doc_type = (doc_type or "").strip().upper()
#     return doc_type if doc_type in ("BRD", "SRC") else None


# def _find_document(doc_type_raw, project_id):
#     """Shared lookup used by GET / PUT / download.
#     Returns (project, doc, doc_type, error_response). error_response is None on success.
#     Every failure has its own message so you can see exactly what was received."""
#     doc_type = _clean_doc_type(doc_type_raw)
#     if not doc_type:
#         return None, None, None, (jsonify({
#             "error": "doc_type must be BRD or SRC",
#             "received": doc_type_raw}), 400)

#     project = Project.query.get(project_id)
#     if not project:
#         return None, None, doc_type, (jsonify({
#             "error": "Project not found",
#             "project_id": project_id}), 404)

#     doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
#     if not doc:
#         existing = [d.DocumentType for d in Documentation.query.filter_by(ProjectID=project_id).all()]
#         logger.warning("Document lookup failed: project=%s type=%s existing=%s", project_id, doc_type, existing)
#         return project, None, doc_type, (jsonify({
#             "error": f"{doc_type} not found for project {project_id}. Run requirements-intake first.",
#             "project_id": project_id,
#             "doc_type": doc_type,
#             "existing_documents": existing}), 404)
#     return project, doc, doc_type, None


# def _diagrams_for_docx(project_id):
#     """Simple {DiagramType, DiagramData} list, as build_document expects."""
#     return [
#         {"DiagramType": d.DiagramType, "DiagramData": d.DiagramData}
#         for d in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
#     ]


# def _build_word_file(doc_type, content, project, diagrams=None):
#     """Builds the .docx in a unique folder under /tmp (safe on Cloud Run).
#     Returns (file_path, file_name)."""
#     file_name = f"{doc_type}_{_safe_name(project.ProjectName)}_{project.ProjectID}.docx"
#     work_dir = os.path.join(TEMP_DIR, f"docs_{uuid.uuid4().hex}")
#     os.makedirs(work_dir, exist_ok=True)
#     file_path = os.path.join(work_dir, file_name)
#     build_document(doc_type, content, project, file_path, diagrams=diagrams)
#     return file_path, file_name


# # ======================================================================
# # 13. ENDPOINT 1 - requirements intake
# #     POST /requirements-intake/<project_id>
# #     Body: {"message": "...", "force_generate": false}
# # ======================================================================
# def _ctx_hash(context):
#     return hashlib.sha256((context or "").encode("utf-8")).hexdigest()


# def _store_doc_meta(project_id, ctx_hash, quality):
#     """Remember which conversation text the saved BRD/SRC were generated from."""
#     conv = Conversation.query.filter_by(project_id=project_id).first()
#     if not conv:
#         return
#     data = dict(conv.conversation_data or {})
#     data["doc_meta"] = {"hash": ctx_hash, "quality": quality,
#                         "generated_at": datetime.now().isoformat(timespec="seconds")}
#     conv.conversation_data = data
#     db.session.commit()


# def _reuse_saved_documents(project, user_message):
#     """Zero-cost path. If this exact message is already part of the saved conversation AND the saved BRD/SRC
#     were generated from exactly that conversation, return the SAVED documents (including any edits the user
#     made in the editor) instead of paying for a full regeneration. Returns a Flask response or None."""
#     conv = Conversation.query.filter_by(project_id=project.ProjectID).first()
#     cd = (conv.conversation_data if conv else None) or {}
#     qa = cd.get("conversation") or []
#     if not any((x.get("A") or "").strip() == user_message for x in qa if isinstance(x, dict)):
#         return None
#     meta = cd.get("doc_meta") or {}
#     if meta.get("hash") != _ctx_hash(get_project_context(project.ProjectID)):
#         return None
#     docs = {}
#     for doc_type in ("BRD", "SRC"):
#         row = Documentation.query.filter_by(ProjectID=project.ProjectID, DocumentType=doc_type).first()
#         if not row or not row.DocumentContent:
#             return None
#         try:
#             docs[doc_type] = json.loads(row.DocumentContent)
#         except Exception:  # noqa: BLE001
#             return None
#     logger.info("requirements-intake: project %s unchanged -> returned saved documents (no AI cost)", project.ProjectID)
#     return jsonify({
#         "status": "documents_generated",
#         "message": "BRD and SRC are already generated for this requirement text - returned the saved versions "
#                    "(no new AI cost). Send \"regenerate\": true to rebuild them from scratch.",
#         "reused": True,
#         "summary_of_understanding": None,
#         "quality": meta.get("quality"),
#         "usage": {"estimated_cost_usd": 0.0, "llm_calls": 0},
#         "brd": docs["BRD"],
#         "src": docs["SRC"],
#     }), 200


# _INTAKE_BUSY = set()
# _INTAKE_BUSY_LOCK = threading.Lock()


# @documents_blueprint.route('/requirements-intake/<int:project_id>', methods=['POST'])
# def requirements_intake(project_id):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     data = request.get_json(silent=True) or {}
#     user_message = (data.get("message") or "").strip()
#     force_generate = bool(data.get("force_generate", False))
#     regenerate = bool(data.get("regenerate", False))
#     if not user_message:
#         return jsonify({"error": "Please provide a 'message' field with your requirements"}), 400

#     if not regenerate:
#         reused = _reuse_saved_documents(project, user_message)
#         if reused is not None:
#             return reused

#     # one generation per project at a time: a double click / client retry / proxy timeout-retry would
#     # otherwise start a second, fully paid generation while the first one is still running
#     with _INTAKE_BUSY_LOCK:
#         if project_id in _INTAKE_BUSY:
#             return jsonify({
#                 "status": "generation_in_progress",
#                 "message": "The documents for this project are still being generated. Please wait - "
#                            "do not resend; fetch them with GET /documentation/edit/BRD/{id} once finished."
#             }), 409
#         _INTAKE_BUSY.add(project_id)
#     try:
#         reset_usage()
#         return _requirements_intake_impl(project, project_id, user_message, force_generate)
#     finally:
#         with _INTAKE_BUSY_LOCK:
#             _INTAKE_BUSY.discard(project_id)


# def _requirements_intake_impl(project, project_id, user_message, force_generate):
#     existing_context = get_project_context(project_id)
#     analysis = {"enough_information": True, "summary_of_understanding": None}

#     if not force_generate:
#         analysis_prompt = f"""
# You are a senior Business Analyst. Decide whether we have enough information to create a high-quality Business Requirements
# Document (BRD) and Software Requirements Document (SRC).

# Project Name: {project.ProjectName}

# Existing Conversation Context:
# {existing_context if existing_context else "None"}

# New User Message:
# {user_message}

# Evaluate these areas and mark each "Present" or "Missing":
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
#   "clarifying_questions": ["Question 1?", "Question 2?"],
#   "summary_of_understanding": "Short summary of what you understood so far"
# }}

# Rules:
# - If enough_information is true -> clarifying_questions must be an empty array
# - Ask a maximum of 4 focused clarifying questions that fill the biggest gaps
# - Be pragmatic: if problem, users, main features and at least one constraint are present, set enough_information to true
# """
#         try:
#             analysis = json.loads(extract_json_only(openai_response(analysis_prompt)))
#         except Exception as e:  # noqa: BLE001
#             logger.error(f"Analysis failed: {e}")
#             return jsonify({"error": "Failed to analyze requirements", "details": str(e)}), 500

#     _append_requirement_message(project_id, user_message)

#     if not analysis.get("enough_information", False):
#         return jsonify({
#             "status": "need_more_info",
#             "message": "I need some more details before I can generate high-quality BRD and SRC documents.",
#             "summary_of_understanding": analysis.get("summary_of_understanding"),
#             "missing_areas": analysis.get("missing_areas", []),
#             "clarifying_questions": analysis.get("clarifying_questions", []),
#             "next_action": "Please answer the clarifying questions and send another message "
#                            "(or send force_generate=true to generate with what we have)."
#         }), 200

#     full_context = get_project_context(project_id)

#     try:
#         brd_content, src_content, quality = generate_quality_documents(project, full_context)
#     except Exception as e:  # noqa: BLE001
#         logger.error(f"Document generation failed: {e}")
#         return jsonify({"error": "Failed to generate documents", "details": str(e)}), 500

#     _save_document(project, "BRD", brd_content)
#     _save_document(project, "SRC", src_content)
#     db.session.commit()
#     _store_doc_meta(project_id, _ctx_hash(full_context), quality)

#     generate_diagrams(project, full_context)

#     usage = get_usage()
#     logger.info("requirements-intake project %s done: ~$%s over %s LLM calls",
#                 project_id, usage["estimated_cost_usd"], usage["llm_calls"])

#     return jsonify({
#         "status": "documents_generated",
#         "message": "BRD and SRC have been generated and quality-checked.",
#         "summary_of_understanding": analysis.get("summary_of_understanding"),
#         "quality": quality,
#         "usage": usage,
#         "brd": brd_content,
#         "src": src_content
#     }), 200


# # ======================================================================
# # 14. ENDPOINT 2 - Word download links
# #     GET /documentation/BRD-SRC/<project_id>
# #         -> returns {"brd_download_link": ..., "src_download_link": ...}
# #     GET /documentation/download/<doc_type>/<project_id>
# #         -> builds the Word file on demand from the saved JSON and streams it
# #            (no dependency on local disk, so it works on Cloud Run)
# # ======================================================================
# @documents_blueprint.route('/documentation/BRD-SRC/<int:project_id>', methods=['GET'])
# def download_brd_src_documentation(project_id: int):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found", "project_id": project_id}), 404

#     links = {}
#     for doc_type, key in [("BRD", "brd_download_link"), ("SRC", "src_download_link")]:
#         doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
#         if not doc:
#             return jsonify({"error": f"{doc_type} not found for this project. Run requirements-intake first."}), 404
#         links[key] = url_for('documents.download_single_document',
#                              doc_type=doc_type, project_id=project_id, _external=True)

#     return jsonify(links), 200


# @documents_blueprint.route('/documentation/download/<string:doc_type>/<int:project_id>', methods=['GET'])
# def download_single_document(doc_type, project_id):
#     project, doc, doc_type, err = _find_document(doc_type, project_id)
#     if err:
#         return err

#     try:
#         content = json.loads(doc.DocumentContent)
#         diagrams = _diagrams_for_docx(project_id) if doc_type == "SRC" else None
#         file_path, file_name = _build_word_file(doc_type, content, project, diagrams)
#     except Exception as e:  # noqa: BLE001
#         logger.error(f"Failed to build {doc_type} Word file: {e}")
#         return jsonify({
#             "error": "Failed to parse the stored document or create the Word file.",
#             "details": str(e)
#         }), 500

#     return send_file(
#         file_path,
#         as_attachment=True,
#         download_name=file_name,
#         mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
#     )


# # kept so older code that imported the first function name keeps working (no second route)
# download_brd_src = download_brd_src_documentation


# # ======================================================================
# # 15. ENDPOINT 3 - edit a generated BRD / SRC
# #     GET /documentation/edit/<doc_type>/<project_id>
# #         -> returns the stored document JSON (content + sections) so the frontend
# #            can show it in an editor / user view. For SRC also returns diagrams
# #            with editable "blocks" (edit only block content, not the whole diagram).
# #     PUT /documentation/edit/<doc_type>/<project_id>
# #         Body: {
# #           "content": { ...the edited document JSON... },   # optional if only diagrams
# #           "diagrams": [ { "DiagramID"| "DiagramType", "blocks": [{"key":"content","value":"..."}] } ]  # SRC only
# #         }
# #         -> saves the edited JSON / diagram block content, validates by building the Word file
# #            and returns download link + updated content + diagrams (with blocks)
# #     doc_type : BRD or SRC
# # ======================================================================
# def _ordered_json(payload, status=200):
#     """JSON response that keeps the key order exactly as stored.
#     (Flask's jsonify sorts keys alphabetically, which scrambles the sections, the table
#     columns and the fields of every item - and the scrambled copy would then be saved back.)"""
#     return Response(json.dumps(payload, ensure_ascii=False, sort_keys=False),
#                     status=status, mimetype="application/json")


# def _full_editable_content(doc_type, content, project):
#     """Everything that appears in the Word file, as one ordered JSON object:
#     Document Control, Revision History, Review and Sign-off (these three are generated from
#     the project when not stored yet) followed by every stored section in its stored order."""
#     control = content.get("Document Control") if isinstance(content.get("Document Control"), dict) else {}
#     version = str(control.get("Version") or "1.0")
#     author = str(control.get("Author") or ("Business Analyst" if doc_type == "BRD" else "Systems Analyst"))
#     today = str(datetime.now().date())

#     full = {}
#     if control:
#         full["Document Control"] = control
#     revision = content.get("Revision History")
#     full["Revision History"] = revision if isinstance(revision, list) and revision \
#         else default_revision_history(version, today, author)
#     signoff = content.get("Review and Sign-off")
#     full["Review and Sign-off"] = signoff if isinstance(signoff, list) and signoff \
#         else default_signoff(project)
#     for key, value in content.items():
#         if key not in FRONT_MATTER_KEYS:
#             full[key] = value
#     return full


# def _section_type(value):
#     if isinstance(value, list):
#         return "list"
#     if isinstance(value, dict):
#         return "object"
#     return "text"


# def _load_diagrams(project_id, for_editor=False):
#     """Load diagrams for a project.
#     When for_editor=True, each diagram is returned with an editable 'blocks' array
#     so the frontend can show / edit only the diagram content (not the whole diagram object).
#     """
#     rows = SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
#     result = []
#     for d in rows:
#         item = {
#             "DiagramID": d.DiagramID,
#             "DiagramType": d.DiagramType,
#             "DiagramName": d.DiagramName,
#             "DiagramData": d.DiagramData,
#         }
#         if for_editor:
#             # Single editable block containing the full diagram source.
#             # Frontend edits only block content; structure (type/name) stays intact.
#             item["blocks"] = [
#                 {
#                     "key": "content",
#                     "type": "text",
#                     "value": d.DiagramData or "",
#                 }
#             ]
#         result.append(item)
#     return result


# def _apply_diagram_block_updates(project_id, diagrams_payload):
#     """Update only the content of diagram blocks (DiagramData).
#     Accepts a list of objects that may contain:
#       - DiagramID (preferred) or DiagramType
#       - blocks: [{ "key": "content", "value": "...new source..." }]
#       - or DiagramData / content directly
#     Returns the updated diagram list (editor format).
#     """
#     if not isinstance(diagrams_payload, list):
#         return _load_diagrams(project_id, for_editor=True)

#     for item in diagrams_payload:
#         if not isinstance(item, dict):
#             continue
#         diagram = None
#         did = item.get("DiagramID")
#         if did is not None:
#             diagram = SystemArchitectureDiagram.query.filter_by(
#                 ProjectID=project_id, DiagramID=did
#             ).first()
#         if diagram is None and item.get("DiagramType"):
#             diagram = SystemArchitectureDiagram.query.filter_by(
#                 ProjectID=project_id, DiagramType=item["DiagramType"]
#             ).first()
#         if diagram is None:
#             continue

#         new_data = None
#         blocks = item.get("blocks")
#         if isinstance(blocks, list):
#             for b in blocks:
#                 if isinstance(b, dict) and b.get("key") in (None, "content", "DiagramData"):
#                     if "value" in b:
#                         new_data = b["value"]
#                         break
#         if new_data is None and "DiagramData" in item:
#             new_data = item["DiagramData"]
#         if new_data is None and "content" in item:
#             new_data = item["content"]

#         if new_data is not None and isinstance(new_data, str):
#             diagram.DiagramData = new_data

#     try:
#         db.session.commit()
#     except Exception:
#         db.session.rollback()
#         raise
#     return _load_diagrams(project_id, for_editor=True)


# @documents_blueprint.route('/documentation/edit/<string:doc_type>/<int:project_id>', methods=['GET'])
# def get_editable_document(doc_type, project_id):
#     project, doc, doc_type, err = _find_document(doc_type, project_id)
#     if err:
#         return err

#     try:
#         stored = json.loads(doc.DocumentContent)
#         if not isinstance(stored, dict):
#             raise ValueError("stored document is not a JSON object")
#     except Exception as e:  # noqa: BLE001
#         logger.error(f"Stored {doc_type} is not valid JSON: {e}")
#         return jsonify({"error": "Stored document could not be read", "details": str(e)}), 500

#     content = _full_editable_content(doc_type, stored, project)
#     payload = {
#         "project_id": project_id,
#         "doc_type": doc_type,
#         "document_title": doc.DocumentTitle,
#         "last_modified": str(doc.LastModifiedDate) if doc.LastModifiedDate else None,
#         # every section that is in the Word file, in document order - all of it editable
#         "content": content,
#         # same data as an ordered array (handy for rendering one editor block per section)
#         "sections": [{"key": k, "type": _section_type(v), "value": v} for k, v in content.items()],
#     }
#     if doc_type == "SRC":
#         # diagrams are appended to the SRC Word file automatically.
#         # Returned with editable "blocks" so the frontend can edit only block content
#         # (not the whole diagram structure) in the same endpoint response.
#         payload["diagrams"] = _load_diagrams(project_id, for_editor=True)
#     return _ordered_json(payload, 200)


# @documents_blueprint.route('/documentation/edit/<string:doc_type>/<int:project_id>', methods=['PUT'])
# def update_edited_document(doc_type, project_id):
#     """Body: {"content": {...}}
#     Sections that are NOT sent keep their stored value (so a partial payload can never delete content).
#     To delete a section on purpose send it as null. Send {"replace": true} to replace the whole document."""
#     logger.info("PUT edit: raw doc_type=%r project_id=%r", doc_type, project_id)

#     project, doc, doc_type, err = _find_document(doc_type, project_id)
#     if err:
#         return err

#     data = request.get_json(silent=True) or {}
#     incoming = data.get("content")
#     # content is required unless the caller is only updating diagram blocks
#     diagrams_incoming = data.get("diagrams")
#     only_diagrams = isinstance(diagrams_incoming, list) and (not isinstance(incoming, dict) or not incoming)

#     if not only_diagrams and (not isinstance(incoming, dict) or not incoming):
#         return jsonify({"error": "Please send the edited document as a non-empty JSON object in the 'content' field "
#                                  "(or send 'diagrams' to update diagram blocks only)"}), 400
#     replace = bool(data.get("replace", False))

#     try:
#         stored = json.loads(doc.DocumentContent) if doc.DocumentContent else {}
#         if not isinstance(stored, dict):
#             stored = {}
#     except Exception:  # noqa: BLE001
#         stored = {}

#     if only_diagrams:
#         content = dict(stored)
#     elif replace:
#         content = dict(incoming)
#     else:
#         content = dict(stored)           # keeps the stored order
#         for key, value in incoming.items():
#             if value is None:
#                 content.pop(key, None)   # explicit delete
#             else:
#                 content[key] = value     # existing key keeps its position, new key goes to the end

#     # Apply diagram block content updates (SRC only) BEFORE building the Word file
#     editor_diagrams = None
#     if doc_type == "SRC":
#         try:
#             if isinstance(diagrams_incoming, list):
#                 editor_diagrams = _apply_diagram_block_updates(project_id, diagrams_incoming)
#             else:
#                 editor_diagrams = _load_diagrams(project_id, for_editor=True)
#         except Exception as e:  # noqa: BLE001
#             logger.error(f"Failed to update diagram blocks: {e}")
#             return jsonify({"error": "Failed to update diagram block content.", "details": str(e)}), 500

#     # Build the Word file first as a validity check - if it fails, the stored document is left untouched.
#     # The file lives in /tmp only; the download link below rebuilds it on demand.
#     try:
#         diagrams_for_docx = None
#         if doc_type == "SRC":
#             diagrams_for_docx = [
#                 {"DiagramType": d["DiagramType"], "DiagramData": d["DiagramData"]}
#                 for d in (editor_diagrams or [])
#             ]
#         _build_word_file(doc_type, content, project, diagrams_for_docx)
#     except Exception as e:  # noqa: BLE001
#         logger.error(f"Failed to build edited {doc_type} Word file: {e}")
#         return jsonify({"error": "Failed to create the Word file from the edited content.", "details": str(e)}), 500

#     try:
#         doc.DocumentContent = json.dumps(content, ensure_ascii=False)
#         doc.LastModifiedDate = datetime.now().date()
#         db.session.commit()
#     except Exception as e:  # noqa: BLE001
#         db.session.rollback()
#         logger.error(f"Failed to save edited {doc_type}: {e}")
#         return jsonify({"error": "Failed to save the edited document.", "details": str(e)}), 500

#     # ?v=<timestamp> stops the browser showing an older cached copy
#     link = url_for('documents.download_single_document',
#                    doc_type=doc_type, project_id=project_id, _external=True) + f"?v={int(datetime.now().timestamp())}"
#     full_content = _full_editable_content(doc_type, content, project)
#     response_payload = {
#         "message": f"{doc_type} updated successfully",
#         "project_id": project_id,
#         "doc_type": doc_type,
#         "download_link": link,
#         "content": full_content,
#         "sections": [{"key": k, "type": _section_type(v), "value": v} for k, v in full_content.items()],
#     }
#     if doc_type == "SRC":
#         # same endpoint returns the (possibly modified) diagrams with blocks
#         response_payload["diagrams"] = editor_diagrams or _load_diagrams(project_id, for_editor=True)
#     return _ordered_json(response_payload, 200)

# documents.py
"""
BRD + SRC generation with a built-in quality gate.

Pipeline (POST /requirements-intake/<project_id>)
  1. if documents already exist and the message is only a greeting / has no new requirements
     -> friendly "already generated" reply (no AI generation)
  2. check the requirement message is detailed enough (else ask questions)
  3. start the generation in a BACKGROUND thread and return 202 immediately (no 502 / timeout)
     - extract a structured PROJECT BRIEF from the raw text
     - generate the BRD section-group by section-group, score + revise until target score
     - generate the SRC (traceable to the BRD ids) and run the same gate
     - save both, generate diagrams
  4. the frontend re-sends the SAME message every few seconds:
       generation_in_progress (202) -> keep waiting
       documents_generated    (200) -> finished, documents are in the response

Download (GET /documentation/BRD-SRC/<project_id>) returns links to both Word files.
Each link is built on demand from the saved JSON (GET /documentation/download/<doc_type>/<project_id>),
so it works on Cloud Run where local disk is temporary and per-instance.

Optional environment variables (all have defaults)
  DOC_MODEL=gpt-4o   DOC_FAST_MODEL=gpt-4o-mini   DOC_TARGET_SCORE=95
  DOC_MAX_REVISION_ROUNDS=2   DOC_LLM_REVIEW=1   DOC_MAX_WORKERS=4
"""
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from services_v2 import (openai_response, openai_json_response, TruncatedError,
                         reset_usage, get_usage)
from flask import Blueprint, request, jsonify, url_for, Response, send_file, current_app

from models import db, Project, Documentation, Conversation, SystemArchitectureDiagram
from content import PROMPT_TEMPLATES
from doc_export import (build_document, default_revision_history, default_signoff,
                        FRONT_MATTER_KEYS)

logger = logging.getLogger(__name__)
documents_blueprint = Blueprint('documents', __name__)

DOC_MODEL = os.getenv("DOC_MODEL", "gpt-4o-mini")
FAST_MODEL = os.getenv("DOC_FAST_MODEL", "gpt-4o-mini")
TARGET_SCORE = int(os.getenv("DOC_TARGET_SCORE", "80"))
MAX_ROUNDS = int(os.getenv("DOC_MAX_REVISION_ROUNDS", "2"))
LLM_REVIEW = os.getenv("DOC_LLM_REVIEW", "1") != "0"
MAX_WORKERS = int(os.getenv("DOC_MAX_WORKERS", "4"))
# model for the AI reviewer whose findings drive a rewrite (default = same as before)
REVIEW_MODEL = os.getenv("DOC_REVIEW_MODEL", DOC_MODEL)
# the review of the LAST round is only a report (nothing is rewritten after it) -> cheap model
REPORT_REVIEW_MODEL = os.getenv("DOC_REPORT_REVIEW_MODEL", FAST_MODEL)

# Cloud Run: only /tmp is writable (and it is per-instance and temporary)
TEMP_DIR = tempfile.gettempdir()


# ======================================================================
# 1. Small utilities
# ======================================================================
def get_project_context(project_id: int) -> str:
    """Full, verbatim Q&A text (no lossy summary) - this is what the documents are built from."""
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if not conversation or not conversation.conversation_data:
        return ""
    qa_list = conversation.conversation_data.get("conversation") or []
    return "\n\n".join(
        f"Q: {qa.get('Q')}\nA: {qa.get('A')}" for qa in qa_list if qa.get("Q") or qa.get("A")
    ).strip()


def extract_json_only(response_text: str) -> str:
    """Strips markdown fences / chatter and returns the outermost JSON object."""
    text = (response_text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return text[start:end + 1]
    return text


def _ask_json(prompt, model=None, max_tokens=12000, temperature=0.2, retries=3):
    last = None
    for attempt in range(1, retries + 1):
        try:
            raw = openai_json_response(prompt, model=model or DOC_MODEL,
                                       temperature=temperature, max_tokens=max_tokens)
            data = json.loads(extract_json_only(raw))
            if isinstance(data, dict) and data:
                return data
            last = ValueError("model returned empty or non-object JSON")
        except TruncatedError as exc:
            last = exc
            if max_tokens >= 16000:
                break
            max_tokens = min(max_tokens * 2, 16000)
        except Exception as exc:
            last = exc
            logger.warning("JSON call failed (attempt %s/%s): %s", attempt, retries, exc)
    raise RuntimeError(f"AI call failed after {retries} attempts: {last}")


def _jd(obj, **kw):
    """json.dumps without padding spaces: identical content, ~5-10% fewer prompt tokens."""
    kw.setdefault("ensure_ascii", False)
    kw.setdefault("separators", (",", ":"))
    return json.dumps(obj, **kw)


def _norm_key(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _pick(data, keys):
    """Return {key: value} for the wanted keys, tolerant to small key-name differences."""
    lookup = {_norm_key(k): v for k, v in data.items()}
    out = {}
    for k in keys:
        if k in data:
            out[k] = data[k]
        elif _norm_key(k) in lookup:
            out[k] = lookup[_norm_key(k)]
    return out


def _flat(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return " ".join(_flat(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return " ".join(_flat(x) for x in v)
    return str(v)


def _words(v):
    return len(_flat(v).split())


def _has_digit(v):
    return bool(re.search(r"\d", _flat(v)))


def _dicts(v):
    return [i for i in v if isinstance(i, dict)] if isinstance(v, list) else []


def _coerce(value, expected):
    """Make the model output match the expected container type (list / dict / str)."""
    if expected == "list":
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            lists = [x for x in value.values() if isinstance(x, list)]
            if len(lists) == 1:
                return lists[0]
            if value and all(isinstance(x, dict) for x in value.values()):
                return list(value.values())
        return []
    if expected == "str":
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return "\n\n".join(_flat(x) for x in value)
        return _flat(value)
    if expected == "dict":
        return value if isinstance(value, dict) else {}
    return value


# ======================================================================
# 2. Section specifications (used by prompts AND by the revision step)
# ======================================================================
BRD_SPEC = {
    "Executive Summary": ("str",
        'string with 3 paragraphs separated by a blank line: (1) the business need and the quantified problem, '
        '(2) the proposed solution and the value it delivers, (3) scope, timeline and budget headline. 160-260 words.'),
    "Business Background and Problem Statement": ("dict",
        '{"Current Situation": str (60+ words), "Problem Statement": str (60+ words), '
        '"Business Impact": [str, ...] (4+ bullets, quantified wherever the source gives numbers)}'),
    "Business Objectives": ("list",
        '[{"ID":"BO-001","Objective":str,"Measure":str,"Target":str (must contain a number),"Timeframe":str}] '
        '- 4 to 6 SMART objectives'),
    "Proposed Solution": ("dict",
        '{"Overview": str (60+ words), "Key Capabilities": [str] (7-10 one-line items), "Expected Benefits": [str] (5+ items)}'),
    "Scope": ("dict",
        '{"In Scope": [str] (8-14 items), "Out of Scope": [str] (4+ items)}'),
    "Stakeholders": ("list",
        '[{"Role":str,"Responsibilities":str,"Interest":"High|Medium|Low","Influence":"High|Medium|Low"}] '
        '- 6 to 10 rows, include external parties (payment gateway, SMS/email provider, regulators) when relevant'),
    "Business Requirements": ("list",
        '[{"ID":"BR-001","Requirement":"The business requires ... (one clear need)","Priority":"High|Medium|Low",'
        '"Rationale":str (15+ words, explains the business value),"Linked Objective":"BO-001",'
        '"Source":"Client input|Derived (best practice)"}]'),
    "Business Rules": ("list",
        '[{"ID":"BRL-001","Rule":str (precise, testable),"Applies To":"BR-001, BR-003"}] - 6+ rules '
        '(policies, eligibility, cancellation/refund, approvals, limits ...)'),
    "Assumptions": ("list", '[{"ID":"AS-001","Assumption":str,"Impact If Invalid":str}] - 4+ items'),
    "Dependencies": ("list", '[{"ID":"DEP-001","Dependency":str,"Owner":str}] - 4+ items'),
    "Constraints": ("list",
        '[{"Type":"Budget|Timeline|Technology|Regulatory|Network|Other","Constraint":str}] - 4+ items taken from the source'),
    "Success Metrics / KPIs": ("list",
        '[{"ID":"KPI-001","KPI":str,"Baseline":str,"Target":str (number),"Timeframe":str,"Linked Objective":"BO-001"}] - 6 to 10 items'),
    "Risks and Mitigations": ("list",
        '[{"ID":"RSK-001","Risk":str,"Category":"Business|Technical|Compliance|Operational|Financial",'
        '"Impact":"High|Medium|Low","Probability":"High|Medium|Low","Mitigation":str (concrete, 10+ words),"Owner":str}] '
        '- 7+ risks; must include data privacy/compliance and security/payment risks when relevant'),
    "Timeline and Milestones": ("list",
        '[{"Milestone":str,"Target":str (week/month from kickoff),"Deliverable":str}] - 5+ items, consistent with the stated timeline'),
    "Glossary": ("list", '[{"Term":str,"Definition":str}] - 8+ items'),
}
BRD_SECTIONS = list(BRD_SPEC.keys())
BRD_PARTS = [
    ("brd_part_a", ["Executive Summary", "Business Background and Problem Statement", "Business Objectives",
                    "Proposed Solution", "Scope", "Stakeholders"]),
    ("brd_part_b", ["Business Requirements", "Business Rules", "Assumptions", "Dependencies",
                    "Constraints", "Success Metrics / KPIs"]),
    ("brd_part_c", ["Risks and Mitigations", "Timeline and Milestones", "Glossary"]),
]

FR_FORMAT = (
    '{"Module":str,"Title":str,"Description":"The system shall ... (one atomic, testable capability)",'
    '"Priority":"High|Medium|Low","Actors":[str],"Preconditions":[str],"Input":str (fields, types, limits),'
    '"Process":str (numbered steps in one string: "1) ... 2) ..."),"Output":str,'
    '"Validations and Business Rules":[str] (2+),"Error Handling":[str] (1+ : condition -> system response),'
    '"Acceptance Criteria":[str] (3-6 items in Given/When/Then form; at least one negative case and one measurable criterion),'
    '"Related BR":["BR-001"]}'
)

SRC_SPEC = {
    "Introduction": ("dict",
        '{"Purpose": str (40+ words), "Scope": str (50+ words), "Intended Audience": str (25+ words), '
        '"Definitions, Acronyms and Abbreviations": [{"Term":str,"Definition":str}] (8+), '
        '"References": [str] (3+), "Document Conventions": str (explain IDs, priorities and the word "shall")}'),
    "Overall Description": ("dict",
        '{"Product Perspective": str (50+ words), "Product Functions Summary": [str] (8+), '
        '"User Classes and Characteristics": [{"Role":str,"Description":str,"Key Needs":str,"Access Level":str}] (4+), '
        '"Operating Environment": [str] (3+), "Design and Implementation Constraints": [str] (4+), '
        '"Assumptions and Dependencies": [str] (4+)}'),
    "Functional Requirements": ("list", "[" + FR_FORMAT + "]"),
    "Role-Based Access Matrix": ("list",
        '[{"Feature":str, "<Role 1>":"Full|Own only|View only|No", "<Role 2>": ..., ...}] - one row per major feature, '
        'one column per user role (use EXACT role names from User Classes), 10+ rows'),
    "Non-Functional Requirements": ("dict",
        '{"Performance":[NFR], "Security":[NFR], "Usability":[NFR], "Reliability and Availability":[NFR], '
        '"Scalability":[NFR], "Compliance and Privacy":[NFR], "Maintainability":[NFR]} where NFR = '
        '{"ID":"NFR-PERF-001","Requirement":"The system shall ... (measurable)","Metric":str,"Target":str (number + unit),'
        '"Verification Method":"Load test|Penetration test|Inspection|Demonstration|Analysis"}; 2+ per category'),
    "External Interface Requirements": ("dict",
        '{"User Interfaces":[str] (3+), "Software Interfaces":[{"System":str,"Purpose":str,"Protocol/Format":str,"Notes":str}] (3+), '
        '"Communication Interfaces":[str] (2+), "Hardware Interfaces":[str] (1+)}'),
    "Data Requirements": ("dict",
        '{"Key Entities":[{"Entity":str,"Description":str,"Key Attributes":str,"Relationships":str}] (6+), '
        '"Data Rules":[str] (4+), "Data Retention and Privacy":[str] (3+)}'),
    "Indicative API Endpoints": ("list",
        '[{"Method":"GET|POST|PUT|PATCH|DELETE","Endpoint":"/api/v1/...","Purpose":str,"Auth":"Public|Bearer (role)"}] - 12+ endpoints'),
    "Requirements Traceability Matrix": ("list", "built automatically by the system"),
    "Open Issues": ("list",
        '[{"ID":"OI-001","Issue":str,"Impact":str,"Suggested Owner":str}] - 2+ genuine open decisions left by the source text'),
}
SRC_SECTIONS = list(SRC_SPEC.keys())


def _spec_lines(spec, keys):
    return "\n".join(f'- "{k}": {spec[k][1]}' for k in keys)


# ======================================================================
# 3. Prompt building
# ======================================================================
_RULES = """
WRITING RULES (apply to everything you write):
1. Use ONLY the names, numbers, integrations and constraints that appear in the PROJECT BRIEF / SOURCE TEXT. Never contradict them.
2. You MAY add standard supporting requirements that any professional analyst would include (audit logging, rate limiting,
   backups, consent, role-based access ...). Never invent clients, vendors, laws or statistics.
3. Every target must be measurable (number, %, time or count). If the source gives no number, propose a sensible one and append "(proposed)".
4. Never write "To be confirmed", "TBD", "N/A" or placeholders. If something is unknown, state a labelled assumption instead.
5. Be specific and unambiguous. Requirements use "shall". Avoid vague words (fast, easy, user-friendly, intuitive, robust,
   seamless, efficient, etc.) unless they are quantified.
6. Use identical terminology everywhere (same role names, same feature names).
7. Return ONLY one valid JSON object. No markdown fences and no commentary.
"""


def _source_block(brief, context):
    return (
        "PROJECT BRIEF (structured facts extracted from the client text):\n"
        f"{json.dumps(brief, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"SOURCE TEXT (verbatim from the client):\n{context}\n"
    )


def _section_prompt(task, label, project, keys, spec, brief, context, extra=""):
    return f"""{_RULES}
{_source_block(brief, context)}
--- TASK-SPECIFIC PART ---
You are a principal business/systems analyst writing the {label} for the project "{project.ProjectName}"
(client: {project.ClientName}). The document must be complete, precise and ready for client sign-off.
TASK: {task}
{extra}
Return a JSON object with EXACTLY these top-level keys, in this order: {_jd(keys)}
Section formats:
{_spec_lines(spec, keys)}
"""


# ======================================================================
# 4. Step A - structured brief
# ======================================================================
def _build_brief(project, context):
    prompt = f"""You are a senior business analyst. Read the client text and extract EVERY fact into a structured brief.
Keep all names, numbers, percentages, counts, prices, durations and technologies exactly as written. Do not invent facts.
TASK: brief
Project name: {project.ProjectName}
Client: {project.ClientName}

SOURCE TEXT:
{context}

Return ONLY a JSON object with these keys:
{{
 "project_name": str, "domain": str, "business_problem": str,
 "current_state_facts": [str],
 "target_users": [{{"role": str, "needs": str}}],
 "features": [{{"name": str, "description": str, "priority": "High|Medium|Low"}}],
 "business_goals": [{{"goal": str, "metric": str, "target": str}}],
 "constraints": {{"budget": str, "timeline": str, "technology": str, "regulatory": str, "network": str, "other": str}},
 "integrations": [str], "platforms": [str],
 "in_scope": [str], "out_of_scope": [str],
 "assumptions": [str], "risks_mentioned": [str], "numbers_and_facts": [str]
}}
Use "" or [] when the text says nothing. List every distinct feature mentioned (do not merge them)."""
    brief = _ask_json(prompt, model=FAST_MODEL, max_tokens=4000)
    brief.setdefault("features", [])
    return brief


# ======================================================================
# 5. Document control + ID normalisation
# ======================================================================
def _doc_control(project, doc_type):
    return {
        "Project Name": project.ProjectName,
        "Client": project.ClientName,
        "Document Type": "Business Requirements Document" if doc_type == "BRD" else "Software Requirements Document",
        "Version": "1.0",
        "Status": "Draft for review",
        "Author": "Business Analyst" if doc_type == "BRD" else "Systems Analyst",
        "Date": str(datetime.now().date()),
    }


def _renumber(items, prefix):
    """Rewrites IDs as PREFIX-001... (ID first). Returns {old_id: new_id}."""
    mapping = {}
    if not isinstance(items, list):
        return mapping
    for n, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        new = f"{prefix}-{n:03d}"
        old = str(it.get("ID", "")).strip()
        if old:
            mapping.setdefault(old, new)
        items[n - 1] = {"ID": new, **{k: v for k, v in it.items() if k != "ID"}}
    return mapping


def _relabel(items, field, mapping):
    if not mapping:
        return
    pattern = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)))
    for it in _dicts(items):
        val = it.get(field)
        if isinstance(val, str):
            it[field] = pattern.sub(lambda m: mapping[m.group(0)], val)
        elif isinstance(val, list):
            it[field] = [pattern.sub(lambda m: mapping[m.group(0)], x) if isinstance(x, str) else x for x in val]


def _finalize_brd(c):
    m_bo = _renumber(c.get("Business Objectives"), "BO")
    m_br = _renumber(c.get("Business Requirements"), "BR")
    _relabel(c.get("Business Requirements"), "Linked Objective", m_bo)
    _relabel(c.get("Success Metrics / KPIs"), "Linked Objective", m_bo)
    _relabel(c.get("Business Rules"), "Applies To", m_br)
    for key, prefix in (("Business Rules", "BRL"), ("Assumptions", "AS"), ("Dependencies", "DEP"),
                        ("Success Metrics / KPIs", "KPI"), ("Risks and Mitigations", "RSK")):
        _renumber(c.get(key), prefix)


def _brd_ids(brd, section, prefix):
    return [str(i.get("ID")) for i in _dicts(brd.get(section))]


def _finalize_src_factory(brd):
    br_ids = set(_brd_ids(brd, "Business Requirements", "BR"))
    br_text = {str(b.get("ID")): _flat(b.get("Requirement")) for b in _dicts(brd.get("Business Requirements"))}

    def finalize(c):
        frs = c.get("Functional Requirements")
        _renumber(frs, "FR")
        for fr in _dicts(frs):
            rel = fr.get("Related BR")
            if isinstance(rel, str):
                rel = re.findall(r"BR-\d+", rel)
            rel = [r for r in (rel or []) if r in br_ids]
            fr["Related BR"] = rel
        for cat, items in (c.get("Non-Functional Requirements") or {}).items() if isinstance(
                c.get("Non-Functional Requirements"), dict) else []:
            code = re.sub(r"[^A-Z]", "", cat.upper())[:4] or "GEN"
            _renumber(items, f"NFR-{code}")
        _renumber(c.get("Open Issues"), "OI")
        # Requirements Traceability Matrix (built from the data, never by the AI)
        matrix = []
        for br_id in sorted(br_ids):
            linked = [fr["ID"] for fr in _dicts(frs) if br_id in (fr.get("Related BR") or [])]
            text = br_text.get(br_id, "")
            matrix.append({
                "Business Requirement": br_id,
                "Description": (text[:110] + "...") if len(text) > 110 else text,
                "Functional Requirements": ", ".join(linked) if linked else "NOT COVERED",
            })
        c["Requirements Traceability Matrix"] = matrix
        # keep the canonical section order
        ordered = {k: c[k] for k in ["Document Control"] + SRC_SECTIONS if k in c}
        c.clear()
        c.update(ordered)

    return finalize


# ======================================================================
# 6. Generation
# ======================================================================
def _generate_brd(project, brief, context):
    content = {"Document Control": _doc_control(project, "BRD")}
    features = len(brief.get("features") or [])
    lo, hi = max(8, min(features, 14)), max(10, min(features + 2, 16))

    task, keys = BRD_PARTS[0][0], BRD_PARTS[0][1]
    part_a = _ask_json(_section_prompt(task, "Business Requirements Document", project, keys, BRD_SPEC, brief, context))
    for k, v in _pick(part_a, keys).items():
        content[k] = _coerce(v, BRD_SPEC[k][0])

    objectives = _jd(content.get("Business Objectives", []), ensure_ascii=False)
    extra_b = (
        f"Objectives already defined (link to them with 'Linked Objective'):\n{objectives}\n"
        f"Write between {lo} and {hi} Business Requirements. Cover EVERY feature in the brief (merge only tiny ones), plus "
        "supporting needs such as notifications, reporting, security/audit and administration where relevant. "
        "Every objective must be linked by at least one requirement."
    )
    extra_c = "Use the budget/timeline constraints from the brief for the milestones."

    def run(part, extra):
        task_id, part_keys = part
        return part, _ask_json(_section_prompt(task_id, "Business Requirements Document", project, part_keys,
                                               BRD_SPEC, brief, context, extra))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, BRD_PARTS[1], extra_b), pool.submit(run, BRD_PARTS[2], extra_c)]
        results = [f.result() for f in futures]
    for (task_id, part_keys), data in results:
        for k, v in _pick(data, part_keys).items():
            content[k] = _coerce(v, BRD_SPEC[k][0])

    ordered = {k: content[k] for k in ["Document Control"] + BRD_SECTIONS if k in content}
    return ordered


def _generate_src(project, brief, context, brd):
    br_list = [{"ID": b.get("ID"), "Requirement": b.get("Requirement"), "Priority": b.get("Priority")}
               for b in _dicts(brd.get("Business Requirements"))]
    br_json = _jd(br_list, ensure_ascii=False)
    brd_digest = _jd({k: brd.get(k) for k in ("Business Objectives", "Scope", "Stakeholders",
                                                     "Business Rules", "Constraints") if k in brd}, ensure_ascii=False)
    label = "Software Requirements Document"
    content = {"Document Control": _doc_control(project, "SRC")}

    # ---- wave 1 (independent calls, run in parallel)
    def intro():
        keys = ["Introduction", "Overall Description"]
        extra = f"Approved BRD digest (stay consistent with it):\n{brd_digest}\nBusiness requirements:\n{br_json}"
        return "intro", _ask_json(_section_prompt("src_intro", label, project, keys, SRC_SPEC, brief, context, extra))

    def nfr():
        keys = ["Non-Functional Requirements"]
        extra = f"Constraints and objectives from the BRD:\n{brd_digest}"
        return "nfr", _ask_json(_section_prompt("src_nfr", label, project, keys, SRC_SPEC, brief, context, extra))

    def interfaces():
        keys = ["External Interface Requirements", "Data Requirements", "Indicative API Endpoints"]
        extra = f"Business requirements to support:\n{br_json}"
        return "ifc", _ask_json(_section_prompt("src_interfaces", label, project, keys, SRC_SPEC, brief, context, extra))

    def plan():
        prompt = f"""You are a systems analyst. Group the business requirements into 5-8 cohesive functional MODULES for the SRC
of "{project.ProjectName}". Every BR id must appear in at least one module. Add cross-cutting modules (e.g. Authentication and
Access Control, Notifications, Administration and Reporting) when the requirements need them.
TASK: src_plan
Business requirements:
{br_json}
PROJECT BRIEF:
{_jd(brief, ensure_ascii=False)}
Return ONLY JSON: {{"modules":[{{"Module":str,"Summary":str,"Covers BR":["BR-001"],"Target FR Count":int (3-5)}}]}}"""
        return "plan", _ask_json(prompt, max_tokens=4000)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = dict(f.result() for f in [pool.submit(fn) for fn in (intro, nfr, interfaces, plan)])

    for k, v in _pick(results["intro"], ["Introduction", "Overall Description"]).items():
        content[k] = _coerce(v, "dict")
    for k, v in _pick(results["nfr"], ["Non-Functional Requirements"]).items():
        content[k] = _coerce(v, "dict")
    for k, v in _pick(results["ifc"], ["External Interface Requirements", "Data Requirements",
                                       "Indicative API Endpoints"]).items():
        content[k] = _coerce(v, SRC_SPEC[k][0])

    # ---- modules (make sure every BR is covered)
    modules = [m for m in _dicts(_coerce(results["plan"].get("modules"), "list")) if m.get("Module")]
    all_ids = [b["ID"] for b in br_list if b.get("ID")]
    covered = {r for m in modules for r in (m.get("Covers BR") or [])}
    missing = [i for i in all_ids if i not in covered]
    if missing or not modules:
        modules.append({"Module": "General and Supporting Capabilities",
                        "Summary": "Remaining business requirements and supporting functions",
                        "Covers BR": missing or all_ids, "Target FR Count": 3})

    # ---- wave 2: functional requirements per module (parallel)
    roles = [r.get("Role") for r in _dicts((content.get("Overall Description") or {}).get("User Classes and Characteristics"))]
    module_names = [m["Module"] for m in modules]

    def fr_for(module):
        covers = [b for b in br_list if b.get("ID") in (module.get("Covers BR") or [])]
        try:
            target = int(module.get("Target FR Count") or 3)
        except (TypeError, ValueError):
            target = 3
        lo, hi = max(3, min(target, 5)), max(4, min(target, 5) + 2)
        extra = (
            f'MODULE: "{module["Module"]}" - {module.get("Summary", "")}\n'
            f"Other modules (do not duplicate their functions): {_jd([n for n in module_names if n != module['Module']])}\n"
            f"User roles available: {_jd(roles)}\n"
            f"Business requirements this module must satisfy:\n{_jd(covers, ensure_ascii=False)}\n"
            f"Write {lo} to {hi} functional requirements. Each one is atomic and testable and covers normal flow, validation, "
            "error handling and a negative case. Set 'Module' to the module name and 'Related BR' to the BR ids it satisfies "
            "(only ids listed above)."
        )
        prompt = _section_prompt("src_fr", label, project, ["Functional Requirements"], SRC_SPEC, brief, context, extra)
        data = _ask_json(prompt)
        items = _dicts(_coerce(_pick(data, ["Functional Requirements"]).get("Functional Requirements", []), "list"))
        for it in items:
            it.setdefault("Module", module["Module"])
            if not it.get("Related BR"):
                it["Related BR"] = module.get("Covers BR") or []
        return items

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        fr_lists = list(pool.map(fr_for, modules))
    content["Functional Requirements"] = [fr for lst in fr_lists for fr in lst]

    # ---- wave 3: access matrix + open issues (parallel)
    fr_titles = [f"{fr.get('Module')}: {fr.get('Title')}" for fr in content["Functional Requirements"]]

    def matrix():
        extra = (f"User roles (use EXACTLY these as column names): {_jd(roles)}\n"
                 f"Functional requirement titles to cover:\n{_jd(fr_titles)}")
        return "matrix", _ask_json(_section_prompt("src_matrix", label, project, ["Role-Based Access Matrix"],
                                                   SRC_SPEC, brief, context, extra), max_tokens=8000)

    def issues():
        extra = f"Assumptions in the BRD:\n{_jd(brd.get('Assumptions', []), ensure_ascii=False)}"
        return "issues", _ask_json(_section_prompt("src_open_issues", label, project, ["Open Issues"],
                                                   SRC_SPEC, brief, context, extra), max_tokens=3000)

    with ThreadPoolExecutor(max_workers=2) as pool:
        res3 = dict(f.result() for f in [pool.submit(matrix), pool.submit(issues)])
    for name, key in (("matrix", "Role-Based Access Matrix"), ("issues", "Open Issues")):
        content[key] = _coerce(_pick(res3[name], [key]).get(key, []), "list")

    return content


# ======================================================================
# 7. Scoring - 100-point rubric computed in code (repeatable, free)
# ======================================================================
PLACEHOLDER_RE = re.compile(r"\b(to be confirmed|tbd|tbc|n/a|lorem ipsum)\b|<\s*>", re.I)
VAGUE_RE = re.compile(r"\b(user[- ]friendly|intuitive|robust|seamless(ly)?|easy to use|fast|quickly|efficient(ly)?|etc\.)\b", re.I)
LEVELS = {"high", "medium", "low"}


class _Check:
    def __init__(self):
        self.parts, self.issues = [], []

    def add(self, weight, frac, issues=None):
        frac = max(0.0, min(1.0, frac))
        self.parts.append((weight, frac))
        if frac < 1 and issues:
            self.issues.extend(issues if isinstance(issues, list) else [issues])

    @property
    def score(self):
        total = sum(w for w, _ in self.parts) or 1
        return round(100 * sum(w * f for w, f in self.parts) / total)


def _issue(section, msg, kind="fix", idx=None, need=None):
    return {"section": section, "kind": kind, "idx": idx, "need": need, "msg": msg}


def _count_check(ck, weight, section, items, minimum, label):
    n = len(items)
    ck.add(weight, n / minimum if minimum else 1,
           _issue(section, f"Only {n} {label}; at least {minimum} are required.", "add", need=minimum - n))


def _item_check(ck, weight, section, items, predicate, msg_fn, cap=10):
    if not items:
        ck.add(weight, 0)
        return
    bad = [(i, it) for i, it in enumerate(items) if not predicate(it)]
    ck.add(weight, 1 - len(bad) / len(items),
           [_issue(section, msg_fn(it), "fix", idx=i) for i, it in bad[:cap]])


def _placeholder_check(ck, weight, content, sections):
    text = _flat({k: content.get(k) for k in sections})
    hits = len(PLACEHOLDER_RE.findall(text))
    ck.add(weight, 1 - max(0, hits - 2) / 6,
           _issue("Document", f"{hits} placeholders such as 'To be confirmed'/'TBD'/'N/A' found. Replace each with a concrete "
                  "statement or a labelled assumption.", "doc"))


def _score_brd(c, brief):
    ck = _Check()
    missing = [s for s in BRD_SECTIONS if not c.get(s)]
    ck.add(10, 1 - len(missing) / len(BRD_SECTIONS), [_issue(s, "Section is missing or empty.", "missing") for s in missing])

    es = c.get("Executive Summary") or ""
    paras = [p for p in _flat(es).split("\n") if p.strip()]
    ck.add(5, min(1, _words(es) / 150, len(paras) / 3),
           _issue("Executive Summary", "Needs 3 paragraphs and 160-260 words: need, solution/value, scope+timeline+budget."))

    bg = c.get("Business Background and Problem Statement") or {}
    ok = [_words(bg.get("Current Situation")) >= 40, _words(bg.get("Problem Statement")) >= 40,
          len(bg.get("Business Impact") or []) >= 3 and _has_digit(bg.get("Business Impact"))]
    ck.add(5, sum(ok) / 3, _issue("Business Background and Problem Statement",
           "Current Situation and Problem Statement need 60+ words each; Business Impact needs 4+ bullets with numbers."))

    objs = _dicts(c.get("Business Objectives"))
    _count_check(ck, 4, "Business Objectives", objs, 4, "business objectives")
    _item_check(ck, 6, "Business Objectives", objs,
                lambda o: all(o.get(k) for k in ("Objective", "Measure", "Target", "Timeframe")) and _has_digit(o.get("Target")),
                lambda o: f"{o.get('ID')}: must be SMART - Measure, numeric Target and Timeframe are all required.")

    sol = c.get("Proposed Solution") or {}
    ck.add(5, (min(1, len(sol.get("Key Capabilities") or []) / 6) + min(1, len(sol.get("Expected Benefits") or []) / 4)
               + min(1, _words(sol.get("Overview")) / 40)) / 3,
           _issue("Proposed Solution", "Needs an overview (60+ words), 7+ key capabilities and 5+ expected benefits."))

    scope = c.get("Scope") or {}
    ck.add(5, (min(1, len(scope.get("In Scope") or []) / 8) + min(1, len(scope.get("Out of Scope") or []) / 4)) / 2,
           _issue("Scope", "Needs 8+ in-scope items and 4+ out-of-scope items."))

    sh = _dicts(c.get("Stakeholders"))
    _count_check(ck, 2, "Stakeholders", sh, 6, "stakeholders")
    _item_check(ck, 3, "Stakeholders", sh,
                lambda s: all(s.get(k) for k in ("Role", "Responsibilities", "Interest", "Influence")),
                lambda s: f"Stakeholder '{s.get('Role')}' has empty fields.")

    brs = _dicts(c.get("Business Requirements"))
    bo_ids = {str(o.get("ID")) for o in objs}
    target_br = max(8, min(len(brief.get("features") or []), 14))
    _count_check(ck, 6, "Business Requirements", brs, target_br, "business requirements")
    _item_check(ck, 9, "Business Requirements", brs,
                lambda b: b.get("Requirement") and str(b.get("Priority", "")).lower() in LEVELS
                and _words(b.get("Rationale")) >= 10 and set(re.findall(r"BO-\d+", _flat(b.get("Linked Objective")))) & bo_ids,
                lambda b: f"{b.get('ID')}: needs Requirement, Priority (High/Medium/Low), a 15+ word Rationale and a valid Linked Objective.")
    linked = set(re.findall(r"BO-\d+", _flat([b.get("Linked Objective") for b in brs])))
    ck.add(3, len(bo_ids & linked) / len(bo_ids) if bo_ids else 0,
           _issue("Business Requirements", "Every business objective must be linked from at least one business requirement.",
                  "add", need=max(1, len(bo_ids - linked))))

    rules = _dicts(c.get("Business Rules"))
    _count_check(ck, 3, "Business Rules", rules, 6, "business rules")
    _item_check(ck, 2, "Business Rules", rules, lambda r: r.get("Rule") and r.get("Applies To"),
                lambda r: f"{r.get('ID')}: Rule and Applies To are required.")

    for sec, n in (("Assumptions", 4), ("Dependencies", 4), ("Constraints", 4)):
        _count_check(ck, 1.5, sec, _dicts(c.get(sec)), n, sec.lower())

    kpis = _dicts(c.get("Success Metrics / KPIs"))
    _count_check(ck, 4, "Success Metrics / KPIs", kpis, 6, "KPIs")
    _item_check(ck, 5, "Success Metrics / KPIs", kpis,
                lambda k: all(k.get(x) for x in ("KPI", "Baseline", "Target", "Timeframe")) and _has_digit(k.get("Target")),
                lambda k: f"{k.get('ID')}: Baseline, numeric Target and Timeframe are required.")

    risks = _dicts(c.get("Risks and Mitigations"))
    _count_check(ck, 4, "Risks and Mitigations", risks, 7, "risks")
    _item_check(ck, 5, "Risks and Mitigations", risks,
                lambda r: str(r.get("Impact", "")).lower() in LEVELS and str(r.get("Probability", "")).lower() in LEVELS
                and _words(r.get("Mitigation")) >= 8 and r.get("Owner") and r.get("Category"),
                lambda r: f"{r.get('ID')}: Category, Impact, Probability, Owner and an 10+ word Mitigation are required.")
    cats = {str(r.get("Category", "")).lower() for r in risks}
    ck.add(2, min(1, len(cats) / 3), _issue("Risks and Mitigations", "Risks must span at least 3 categories (incl. compliance/security)."))

    ms = _dicts(c.get("Timeline and Milestones"))
    _count_check(ck, 3, "Timeline and Milestones", ms, 5, "milestones")
    _count_check(ck, 3, "Glossary", _dicts(c.get("Glossary")), 8, "glossary terms")
    _placeholder_check(ck, 5, c, BRD_SECTIONS)
    return ck.score, ck.issues


def _score_src(c, brief, brd):
    ck = _Check()
    missing = [s for s in SRC_SECTIONS if not c.get(s)]
    ck.add(8, 1 - len(missing) / len(SRC_SECTIONS), [_issue(s, "Section is missing or empty.", "missing")
                                                      for s in missing if s != "Requirements Traceability Matrix"])

    intro = c.get("Introduction") or {}
    parts = [_words(intro.get("Purpose")) >= 30, _words(intro.get("Scope")) >= 35, _words(intro.get("Intended Audience")) >= 15,
             len(_dicts(intro.get("Definitions, Acronyms and Abbreviations"))) >= 8, len(intro.get("References") or []) >= 3,
             bool(intro.get("Document Conventions"))]
    ck.add(5, sum(parts) / len(parts), _issue("Introduction", "Needs Purpose (40+ words), Scope (50+), Audience (25+), 8+ definitions, "
                                                           "3+ references and Document Conventions."))

    od = c.get("Overall Description") or {}
    uc = _dicts(od.get("User Classes and Characteristics"))
    parts = [_words(od.get("Product Perspective")) >= 35, len(od.get("Product Functions Summary") or []) >= 6, len(uc) >= 4,
             all(all(u.get(k) for k in ("Role", "Description", "Key Needs", "Access Level")) for u in uc) if uc else False,
             len(od.get("Operating Environment") or []) >= 2, len(od.get("Design and Implementation Constraints") or []) >= 3,
             len(od.get("Assumptions and Dependencies") or []) >= 3]
    ck.add(6, sum(parts) / len(parts), _issue("Overall Description", "Needs Product Perspective (50+ words), 8+ functions, 4+ fully "
                                                                    "described user classes, environment, constraints, assumptions."))

    frs = _dicts(c.get("Functional Requirements"))
    brs = _dicts(brd.get("Business Requirements"))
    br_ids = {str(b.get("ID")) for b in brs}
    min_fr = max(12, len(brs) + 2)
    _count_check(ck, 8, "Functional Requirements", frs, min_fr, "functional requirements")
    _item_check(ck, 10, "Functional Requirements", frs,
                lambda f: all(f.get(k) for k in ("Module", "Title", "Description", "Priority", "Actors", "Preconditions",
                                                 "Input", "Process", "Output"))
                and "shall" in _flat(f.get("Description")).lower() and str(f.get("Priority", "")).lower() in LEVELS,
                lambda f: f"{f.get('ID')}: missing fields - needs Module, Title, 'shall' Description, Priority, Actors, "
                          "Preconditions, Input, Process, Output.")
    _item_check(ck, 14, "Functional Requirements", frs,
                lambda f: len(f.get("Acceptance Criteria") or []) >= 3 and len(f.get("Error Handling") or []) >= 1
                and len(f.get("Validations and Business Rules") or []) >= 1,
                lambda f: f"{f.get('ID')}: needs 3+ Given/When/Then acceptance criteria (incl. a negative case), 1+ error handling "
                          "and 1+ validation rule.")
    _item_check(ck, 4, "Functional Requirements", frs,
                lambda f: _has_digit(f.get("Acceptance Criteria")) or _has_digit(f.get("Validations and Business Rules")),
                lambda f: f"{f.get('ID')}: add at least one measurable criterion or validation limit (number/length/time).")
    _item_check(ck, 4, "Functional Requirements", frs, lambda f: not VAGUE_RE.search(_flat(f.get("Description"))),
                lambda f: f"{f.get('ID')}: Description uses vague wording - quantify it or rewrite it.")
    covered = set()
    for f in frs:
        covered |= set(f.get("Related BR") or [])
    uncovered = sorted(br_ids - covered)
    ck.add(10, len(covered & br_ids) / len(br_ids) if br_ids else 0,
           _issue("Functional Requirements", "Business requirements with NO functional requirement: " + ", ".join(uncovered) +
                  ". Add functional requirements that satisfy each one (set Related BR).", "add", need=len(uncovered)))
    _item_check(ck, 3, "Functional Requirements", frs, lambda f: bool(f.get("Related BR")),
                lambda f: f"{f.get('ID')}: Related BR must reference a valid business requirement id.")

    roles = [str(u.get("Role")) for u in uc]
    matrix = _dicts(c.get("Role-Based Access Matrix"))
    _count_check(ck, 2, "Role-Based Access Matrix", matrix, 10, "access-matrix rows")
    _item_check(ck, 3, "Role-Based Access Matrix", matrix,
                lambda r: all(role in r for role in roles) and "Feature" in r,
                lambda r: f"Row '{r.get('Feature')}' must have a column for every role: {roles}.")

    nfr = c.get("Non-Functional Requirements") if isinstance(c.get("Non-Functional Requirements"), dict) else {}
    all_nfr = [i for cat in nfr.values() for i in _dicts(cat)]
    ck.add(4, min(1, len([k for k, v in nfr.items() if _dicts(v)]) / 7),
           _issue("Non-Functional Requirements", "Needs 7 categories: Performance, Security, Usability, Reliability and Availability, "
                                                 "Scalability, Compliance and Privacy, Maintainability."))
    _count_check(ck, 3, "Non-Functional Requirements", all_nfr, 16, "NFRs in total")
    ck.add(6, (sum(1 for n in all_nfr if n.get("Metric") and _has_digit(n.get("Target")) and n.get("Verification Method"))
               / len(all_nfr)) if all_nfr else 0,
           _issue("Non-Functional Requirements", "Every NFR needs a Metric, a numeric Target (with unit) and a Verification Method."))
    ck.add(3, (sum(1 for n in all_nfr if not VAGUE_RE.search(_flat(n.get("Requirement")))) / len(all_nfr)) if all_nfr else 0,
           _issue("Non-Functional Requirements", "Remove vague words (fast, robust, intuitive...) - state measurable requirements."))

    ifc = c.get("External Interface Requirements") or {}
    sw = _dicts(ifc.get("Software Interfaces"))
    parts = [len(ifc.get("User Interfaces") or []) >= 3, len(sw) >= 3,
             all(all(s.get(k) for k in ("System", "Purpose", "Protocol/Format", "Notes")) for s in sw) if sw else False,
             len(ifc.get("Communication Interfaces") or []) >= 2, len(ifc.get("Hardware Interfaces") or []) >= 1]
    ck.add(5, sum(parts) / len(parts), _issue("External Interface Requirements",
           "Needs 3+ user interfaces, 3+ fully described software interfaces, 2+ communication and 1+ hardware interface."))

    dr = c.get("Data Requirements") or {}
    ents = _dicts(dr.get("Key Entities"))
    parts = [len(ents) >= 6, all(all(e.get(k) for k in ("Entity", "Description", "Key Attributes", "Relationships")) for e in ents)
             if ents else False, len(dr.get("Data Rules") or []) >= 4, len(dr.get("Data Retention and Privacy") or []) >= 3]
    ck.add(5, sum(parts) / len(parts), _issue("Data Requirements",
           "Needs 6+ fully described entities, 4+ data rules and 3+ retention/privacy rules."))

    api = _dicts(c.get("Indicative API Endpoints"))
    _count_check(ck, 3, "Indicative API Endpoints", api, 12, "API endpoints")
    _item_check(ck, 1, "Indicative API Endpoints", api, lambda a: all(a.get(k) for k in ("Method", "Endpoint", "Purpose", "Auth")),
                lambda a: f"Endpoint {a.get('Endpoint')}: all four fields are required.")
    _count_check(ck, 1, "Open Issues", _dicts(c.get("Open Issues")), 2, "open issues")
    _placeholder_check(ck, 5, c, SRC_SECTIONS)
    return ck.score, ck.issues


# ======================================================================
# 8. AI reviewer (second opinion on clarity, testability, consistency)
# ======================================================================
def _llm_review(doc_type, content, model=None):
    label = "Business Requirements Document" if doc_type == "BRD" else "Software Requirements Document"
    prompt = f"""You are a strict requirements-quality auditor (IEEE 29148 / BABOK). Review this {label}.
TASK: review
Score each dimension from 0 to 20. Be strict: 18-20 means genuinely excellent with nothing important to improve.
Dimensions: completeness, clarity (unambiguous wording), testability (measurable, verifiable), consistency (terms, ids, numbers agree
across sections), traceability (objectives -> BR -> FR, KPIs, rules).
List the most important problems (max 8) as issues. Each issue: "section" (exact top-level section name), "item_id" (e.g. "FR-004" or
"" when the whole section is affected), "problem", "fix".
Return ONLY JSON: {{"completeness":int,"clarity":int,"testability":int,"consistency":int,"traceability":int,
"issues":[{{"section":str,"item_id":str,"problem":str,"fix":str}}]}}

DOCUMENT:
{_jd(content, ensure_ascii=False)}"""
    try:
        data = _ask_json(prompt, model=model or REVIEW_MODEL, max_tokens=3000, temperature=0)
        dims = ("completeness", "clarity", "testability", "consistency", "traceability")
        score = sum(max(0, min(20, int(data.get(d, 0)))) for d in dims)
        issues = []
        for it in data.get("issues") or []:
            if isinstance(it, dict) and it.get("section"):
                issues.append({"section": it["section"], "kind": "review", "idx": None, "item_id": it.get("item_id") or "",
                               "need": None, "msg": f"{it.get('problem', '')} -> {it.get('fix', '')}"})
        return score, issues
    except Exception as exc:  # noqa: BLE001
        logger.warning("AI review skipped: %s", exc)
        return None, []


# ======================================================================
# 9. Revision step - only the weak parts are rewritten
# ======================================================================
CHUNK = 6


def _brief_short(brief):
    return _jd(brief, ensure_ascii=False)


def _revise_prompt(doc_type, section, spec_text, brief, body, issues_text, mode):
    label = "BRD" if doc_type == "BRD" else "SRC"
    return f"""You are a principal analyst improving one section of a {label}.
TASK: revise
{_RULES}
PROJECT BRIEF: {_brief_short(brief)}
SECTION: "{section}"
REQUIRED FORMAT: {spec_text}
PROBLEMS TO FIX:
{issues_text}
{body}
"""


def _find_index(items, item_id):
    for i, it in enumerate(items):
        if isinstance(it, dict) and str(it.get("ID")) == str(item_id):
            return i
    return None


def _revise_section(doc_type, content, section, issues, brief, spec, extra_context=""):
    """Returns a callable result: (section, new_value) - runs inside a thread."""
    spec_type, spec_text = spec.get(section, ("str", ""))
    current = content.get(section)
    issues_text = "\n".join(f"- {i['msg']}" for i in issues)

    # whole section missing -> generate it
    if not current or any(i["kind"] == "missing" for i in issues):
        prompt = _revise_prompt(doc_type, section, spec_text, brief, extra_context,
                                issues_text or "Section is missing.", "missing") + \
            f'\nReturn JSON: {{"{section}": <section content>}}'
        data = _ask_json(prompt)
        return section, _coerce(_pick(data, [section]).get(section), spec_type)

    if isinstance(current, list):
        new_list = list(current)
        # (a) add missing items
        need = max((i["need"] or 0 for i in issues if i["kind"] == "add"), default=0)
        if need > 0:
            existing = [_flat(it)[:80] for it in current]
            prompt = _revise_prompt(doc_type, section, spec_text, brief, extra_context +
                                    f"\nEXISTING ITEMS (do not repeat): {_jd(existing)}", issues_text, "add") + \
                f'\nReturn JSON: {{"items": [ ... at least {need + 1} NEW items in the required format ... ]}}'
            data = _ask_json(prompt)
            new_items = _dicts(_coerce(data.get("items"), "list"))
            new_list.extend(new_items)
        # (b) fix specific items (chunked)
        targets = {}
        for i in issues:
            if i["kind"] in ("fix", "review"):
                idx = i["idx"]
                if idx is None and i.get("item_id"):
                    idx = _find_index(current, i["item_id"])
                if idx is not None and 0 <= idx < len(current):
                    targets.setdefault(idx, []).append(i["msg"])
        idxs = sorted(targets)
        chunks = [idxs[n:n + CHUNK] for n in range(0, len(idxs), CHUNK)][:3]
        for chunk in chunks:
            body = "CURRENT ITEMS:\n" + _jd([current[i] for i in chunk], ensure_ascii=False)
            notes = "\n".join(f"- item {n + 1}: " + " | ".join(targets[i]) for n, i in enumerate(chunk))
            prompt = _revise_prompt(doc_type, section, spec_text, brief, body, notes, "fix") + \
                f'\nReturn JSON: {{"items": [ exactly {len(chunk)} improved items, same order, same IDs ]}}'
            data = _ask_json(prompt)
            fixed = _dicts(_coerce(data.get("items"), "list"))
            if len(fixed) == len(chunk):
                for i, item in zip(chunk, fixed):
                    new_list[i] = item
        return section, new_list

    # dict / string section -> rewrite it whole
    body = "CURRENT CONTENT:\n" + _jd(current, ensure_ascii=False)
    prompt = _revise_prompt(doc_type, section, spec_text, brief, body, issues_text, "fix") + \
        f'\nReturn JSON: {{"{section}": <complete improved section in the required format>}}'
    data = _ask_json(prompt)
    return section, _coerce(_pick(data, [section]).get(section), spec_type)


def _apply_revisions(doc_type, content, issues, brief, spec, extra_context=""):
    by_section = {}
    for i in issues:
        if i["section"] in spec:
            by_section.setdefault(i["section"], []).append(i)
    if not by_section:
        return False
    jobs = list(by_section.items())[:8]

    def run(job):
        section, iss = job
        try:
            return _revise_section(doc_type, content, section, iss, brief, spec, extra_context)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Revision of '%s' failed: %s", section, exc)
            return section, None

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        for section, value in pool.map(run, jobs):
            if value:
                content[section] = value
    return True


# ======================================================================
# 10. Quality loop
# ======================================================================
def _improve(doc_type, content, brief, finalize, score_fn, spec, extra_context=""):
    history = []
    final, det, llm = 0, 0, None
    for round_no in range(MAX_ROUNDS + 1):
        finalize(content)
        det, issues = score_fn(content)
        llm, llm_issues = None, []
        if det >= TARGET_SCORE and LLM_REVIEW:
            # In the last round nothing is rewritten after the review, so it only feeds the report:
            # use the cheap model there. Earlier rounds drive real rewrites -> keep the strong reviewer.
            llm, llm_issues = _llm_review(
                doc_type, content, model=REPORT_REVIEW_MODEL if round_no == MAX_ROUNDS else REVIEW_MODEL)
        final = det if llm is None else round(0.6 * det + 0.4 * llm)
        # a document only passes when it scores >= target AND has no structural gaps
        # (missing sections / missing items / placeholders) and at most 2 broken items
        blocking = [i for i in issues if i["kind"] in ("missing", "add", "doc")]
        broken = [i for i in issues if i["kind"] == "fix"]
        passed = det >= TARGET_SCORE and final >= TARGET_SCORE and not blocking and len(broken) <= 2
        if det >= TARGET_SCORE and not passed:
            final = min(final, TARGET_SCORE - 1)  # never report a passing score while gaps remain
        history.append({"round": round_no, "rule_score": det, "ai_review_score": llm, "score": final})
        logger.info("%s round %s: rules=%s ai=%s final=%s", doc_type, round_no, det, llm, final)
        if passed or round_no == MAX_ROUNDS:
            remaining = [] if passed else (issues + llm_issues)
            break
        if not _apply_revisions(doc_type, content, issues + llm_issues, brief, spec, extra_context):
            remaining = issues + llm_issues
            break
    report = {
        "score": final, "rule_score": det, "ai_review_score": llm, "target": TARGET_SCORE,
        "passed": passed,
        "rounds": history,
        "remaining_issues": [f"{i['section']}: {i['msg']}" for i in remaining[:10]],
    }
    return content, report


def generate_quality_documents(project, context):
    brief = _build_brief(project, context)
    brd = _generate_brd(project, brief, context)
    brd, brd_report = _improve(
        "BRD", brd, brief, _finalize_brd, lambda c: _score_brd(c, brief), BRD_SPEC)

    src = _generate_src(project, brief, context, brd)
    br_ctx = "BUSINESS REQUIREMENTS (valid ids for 'Related BR'):\n" + _jd(
        [{"ID": b.get("ID"), "Requirement": b.get("Requirement")} for b in _dicts(brd.get("Business Requirements"))],
        ensure_ascii=False)
    src, src_report = _improve(
        "SRC", src, brief, _finalize_src_factory(brd), lambda c: _score_src(c, brief, brd), SRC_SPEC, br_ctx)
    return brd, src, {"BRD": brd_report, "SRC": src_report}


# ======================================================================
# 11. Diagrams (unchanged behaviour)
# ======================================================================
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
            raw = openai_text_response(prompt, temperature=0.2)  # plain text, NOT JSON mode
            if diagram_type == "Mermaid Diagram":
                data = format_mermaid_syntax(raw)
            else:
                data = raw.strip()
                data = re.sub(r"^```(?:plantuml)?\s*", "", data, flags=re.IGNORECASE)
                data = re.sub(r"\s*```$", "", data).strip()
                if not data.lower().startswith("@startuml"):
                    data = "@startuml\n" + data
                if not data.lower().endswith("@enduml"):
                    data = data + "\n@enduml"
        except Exception as e:  # noqa: BLE001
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


# ======================================================================
# 12. Database helpers
# ======================================================================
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
    # never store the same requirement text twice (re-submits would otherwise grow every later prompt)
    if not any(qa.get("Q") == "User requirement message" and (qa.get("A") or "").strip() == message
               for qa in qa_list):
        qa_list.append({"Q": "User requirement message", "A": message})
    data = dict(conversation.conversation_data or {})   # keep other keys such as doc_meta / job
    data["conversation"] = qa_list
    conversation.conversation_data = data
    db.session.commit()


def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text or "project").strip("_") or "project"


def _clean_doc_type(doc_type):
    doc_type = (doc_type or "").strip().upper()
    return doc_type if doc_type in ("BRD", "SRC") else None


def _find_document(doc_type_raw, project_id):
    """Shared lookup used by GET / PUT / download.
    Returns (project, doc, doc_type, error_response). error_response is None on success.
    Every failure has its own message so you can see exactly what was received."""
    doc_type = _clean_doc_type(doc_type_raw)
    if not doc_type:
        return None, None, None, (jsonify({
            "error": "doc_type must be BRD or SRC",
            "received": doc_type_raw}), 400)

    project = Project.query.get(project_id)
    if not project:
        return None, None, doc_type, (jsonify({
            "error": "Project not found",
            "project_id": project_id}), 404)

    doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
    if not doc:
        existing = [d.DocumentType for d in Documentation.query.filter_by(ProjectID=project_id).all()]
        logger.warning("Document lookup failed: project=%s type=%s existing=%s", project_id, doc_type, existing)
        return project, None, doc_type, (jsonify({
            "error": f"{doc_type} not found for project {project_id}. Run requirements-intake first.",
            "project_id": project_id,
            "doc_type": doc_type,
            "existing_documents": existing}), 404)
    return project, doc, doc_type, None


def _diagrams_for_docx(project_id):
    """Simple {DiagramType, DiagramData} list, as build_document expects."""
    return [
        {"DiagramType": d.DiagramType, "DiagramData": d.DiagramData}
        for d in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
    ]


def _build_word_file(doc_type, content, project, diagrams=None):
    """Builds the .docx in a unique folder under /tmp (safe on Cloud Run).
    Returns (file_path, file_name)."""
    file_name = f"{doc_type}_{_safe_name(project.ProjectName)}_{project.ProjectID}.docx"
    work_dir = os.path.join(TEMP_DIR, f"docs_{uuid.uuid4().hex}")
    os.makedirs(work_dir, exist_ok=True)
    file_path = os.path.join(work_dir, file_name)
    build_document(doc_type, content, project, file_path, diagrams=diagrams)
    return file_path, file_name


# ======================================================================
# 13. ENDPOINT 1 - requirements intake  (NO new endpoint, no more 502)
#     POST /requirements-intake/<project_id>
#     Body: {"message": "...", "force_generate": false, "regenerate": false}
#
#     Possible responses
#       200 need_more_info              -> show clarifying_questions
#       200 documents_already_generated -> docs exist and the message has no new requirements (e.g. "hi")
#       202 generation_started          -> generation runs in the background; re-send the SAME message to check
#       202 generation_in_progress      -> still running; re-send the SAME message again in a few seconds
#       200 documents_generated         -> finished; brd + src are in the response (saved copy, no AI cost)
#
#     Frontend: after generation_started, re-send the same message every ~5-10 s
#     (WITHOUT "regenerate") until status == documents_generated.
# ======================================================================
GREETING_RE = re.compile(
    r"^\s*(hi+|hello+|hey+|hii+|yo|ok(ay)?|test|thanks?|thank you|good (morning|afternoon|evening))\W*$", re.I)

JOB_STALE_MINUTES = 30


def _ctx_hash(context):
    return hashlib.sha256((context or "").encode("utf-8")).hexdigest()


def _store_doc_meta(project_id, ctx_hash, quality):
    """Remember which conversation text the saved BRD/SRC were generated from."""
    conv = Conversation.query.filter_by(project_id=project_id).first()
    if not conv:
        return
    data = dict(conv.conversation_data or {})
    data["doc_meta"] = {"hash": ctx_hash, "quality": quality,
                        "generated_at": datetime.now().isoformat(timespec="seconds")}
    conv.conversation_data = data
    db.session.commit()


# ---- background job state (kept in the DB so every Cloud Run instance sees it)
def _set_job(project_id, state, error=None, usage=None):
    conv = Conversation.query.filter_by(project_id=project_id).first()
    if not conv:
        return
    data = dict(conv.conversation_data or {})
    data["job"] = {"state": state, "error": error, "usage": usage,
                   "updated_at": datetime.now().isoformat(timespec="seconds")}
    conv.conversation_data = data
    db.session.commit()


def _get_job(project_id):
    conv = Conversation.query.filter_by(project_id=project_id).first()
    job = ((conv.conversation_data if conv else None) or {}).get("job")
    if job and job.get("state") == "running":
        try:
            age = datetime.now() - datetime.fromisoformat(job["updated_at"])
            if age.total_seconds() > JOB_STALE_MINUTES * 60:
                return {"state": "failed", "error": "Previous generation timed out or the server restarted."}
        except Exception:  # noqa: BLE001
            pass
    return job


def _documents_exist(project_id):
    return all(Documentation.query.filter_by(ProjectID=project_id, DocumentType=t).first()
               for t in ("BRD", "SRC"))


def _message_in_conversation(project_id, message):
    conv = Conversation.query.filter_by(project_id=project_id).first()
    qa = ((conv.conversation_data if conv else None) or {}).get("conversation") or []
    return any((x.get("A") or "").strip() == message for x in qa if isinstance(x, dict))


def _has_new_requirements(message, existing_context):
    """Cheap check: is this message real new/changed requirements, or just chat ("hi", thanks, a question)?"""
    if GREETING_RE.match(message) or len(message.split()) < 4:
        return False
    prompt = f"""A BRD and SRC already exist for this project. Decide if the NEW MESSAGE adds, changes or removes
project requirements (features, users, constraints, goals, scope), or is only a greeting / small talk / question.
EXISTING CONTEXT (truncated):
{existing_context[:3000]}

NEW MESSAGE:
{message}

Return ONLY JSON: {{"has_new_requirements": true/false}}"""
    try:
        data = _ask_json(prompt, model=FAST_MODEL, max_tokens=500, temperature=0)
        return bool(data.get("has_new_requirements"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("follow-up classification failed: %s", exc)
        return len(message.split()) >= 8   # fallback heuristic


def _reuse_saved_documents(project, user_message):
    """Zero-cost path. If this exact message is already part of the saved conversation AND the saved BRD/SRC
    were generated from exactly that conversation, return the SAVED documents (including any edits the user
    made in the editor) instead of paying for a full regeneration. Returns a Flask response or None."""
    conv = Conversation.query.filter_by(project_id=project.ProjectID).first()
    cd = (conv.conversation_data if conv else None) or {}
    qa = cd.get("conversation") or []
    if not any((x.get("A") or "").strip() == user_message for x in qa if isinstance(x, dict)):
        return None
    meta = cd.get("doc_meta") or {}
    if meta.get("hash") != _ctx_hash(get_project_context(project.ProjectID)):
        return None
    docs = {}
    for doc_type in ("BRD", "SRC"):
        row = Documentation.query.filter_by(ProjectID=project.ProjectID, DocumentType=doc_type).first()
        if not row or not row.DocumentContent:
            return None
        try:
            docs[doc_type] = json.loads(row.DocumentContent)
        except Exception:  # noqa: BLE001
            return None
    logger.info("requirements-intake: project %s unchanged -> returned saved documents (no AI cost)", project.ProjectID)
    job = cd.get("job") or {}
    return jsonify({
        "status": "documents_generated",
        "message": "BRD and SRC are generated for this requirement text.",
        "reused": True,
        "summary_of_understanding": None,
        "quality": meta.get("quality"),
        "usage": job.get("usage") or {"estimated_cost_usd": 0.0, "llm_calls": 0},
        "brd": docs["BRD"],
        "src": docs["SRC"],
    }), 200


_INTAKE_BUSY = set()
_INTAKE_BUSY_LOCK = threading.Lock()


def _release_busy(project_id):
    with _INTAKE_BUSY_LOCK:
        _INTAKE_BUSY.discard(project_id)


def _generation_worker(app, project_id, full_context):
    """Runs in a background thread: the HTTP request has already returned (202)."""
    with app.app_context():
        try:
            reset_usage()
            project = Project.query.get(project_id)
            brd, src, quality = generate_quality_documents(project, full_context)
            _save_document(project, "BRD", brd)
            _save_document(project, "SRC", src)
            db.session.commit()
            _store_doc_meta(project_id, _ctx_hash(full_context), quality)
            try:
                generate_diagrams(project, full_context)
            except Exception as e:  # noqa: BLE001  (a diagram failure must not lose the documents)
                db.session.rollback()
                logger.error(f"Diagram generation failed: {e}")
            usage = get_usage()
            logger.info("requirements-intake project %s done: ~$%s over %s LLM calls",
                        project_id, usage["estimated_cost_usd"], usage["llm_calls"])
            _set_job(project_id, "done", usage=usage)
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            logger.exception("Background generation failed")
            try:
                _set_job(project_id, "failed", error=str(e))
            except Exception:  # noqa: BLE001
                db.session.rollback()
        finally:
            _release_busy(project_id)
            db.session.remove()


@documents_blueprint.route('/requirements-intake/<int:project_id>', methods=['POST'])
def requirements_intake(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    force_generate = bool(data.get("force_generate", False))
    regenerate = bool(data.get("regenerate", False))
    if not user_message:
        return jsonify({"error": "Please provide a 'message' field with your requirements"}), 400

    # 1. a generation is already running -> never start a second one (also serves as the "status check")
    job = _get_job(project_id)
    if (job and job.get("state") == "running") or project_id in _INTAKE_BUSY:
        return jsonify({
            "status": "generation_in_progress",
            "message": "Your BRD and SRC are still being generated. Please wait - send the same message "
                       "again in a few seconds to check (do not send 'regenerate')."
        }), 202

    if not regenerate:
        # 2. this exact message was already generated -> return the saved documents (no AI cost)
        reused = _reuse_saved_documents(project, user_message)
        if reused is not None:
            return reused

        # 3. documents exist and this message is NOT new requirements (e.g. "hi") -> friendly reply
        #    (a message already stored in the conversation is a retry of a failed run, so it is not "chat")
        if _documents_exist(project_id) and not _message_in_conversation(project_id, user_message) \
                and not _has_new_requirements(user_message, get_project_context(project_id)):
            return jsonify({
                "status": "documents_already_generated",
                "message": "Your BRD and SRC documents are already generated for this project. "
                           "If you want any changes or additions, please send the new or updated "
                           "requirements in your message and I will update the documents.",
                "brd_download_link": url_for('documents.download_single_document', doc_type="BRD",
                                             project_id=project_id, _external=True),
                "src_download_link": url_for('documents.download_single_document', doc_type="SRC",
                                             project_id=project_id, _external=True),
            }), 200

    # 4. one generation per project at a time
    with _INTAKE_BUSY_LOCK:
        if project_id in _INTAKE_BUSY:
            return jsonify({"status": "generation_in_progress",
                            "message": "Your BRD and SRC are still being generated."}), 202
        _INTAKE_BUSY.add(project_id)

    started = False
    try:
        response, started = _requirements_intake_impl(project, project_id, user_message, force_generate)
        return response
    finally:
        if not started:           # the worker thread releases the flag itself when it was started
            _release_busy(project_id)


def _requirements_intake_impl(project, project_id, user_message, force_generate):
    """Returns (flask_response, generation_started)."""
    existing_context = get_project_context(project_id)
    analysis = {"enough_information": True, "summary_of_understanding": None}

    if not force_generate:
        analysis_prompt = f"""
You are a senior Business Analyst. Decide whether we have enough information to create a high-quality Business Requirements
Document (BRD) and Software Requirements Document (SRC).

Project Name: {project.ProjectName}

Existing Conversation Context:
{existing_context if existing_context else "None"}

New User Message:
{user_message}

Evaluate these areas and mark each "Present" or "Missing":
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
  "clarifying_questions": ["Question 1?", "Question 2?"],
  "summary_of_understanding": "Short summary of what you understood so far"
}}

Rules:
- If enough_information is true -> clarifying_questions must be an empty array
- Ask a maximum of 4 focused clarifying questions that fill the biggest gaps
- Be pragmatic: if problem, users, main features and at least one constraint are present, set enough_information to true
"""
        try:
            analysis = json.loads(extract_json_only(openai_response(analysis_prompt)))
        except Exception as e:  # noqa: BLE001
            logger.error(f"Analysis failed: {e}")
            return (jsonify({"error": "Failed to analyze requirements", "details": str(e)}), 500), False

    # greetings / small talk are never stored as project requirements
    if not GREETING_RE.match(user_message):
        _append_requirement_message(project_id, user_message)

    if not analysis.get("enough_information", False):
        return (jsonify({
            "status": "need_more_info",
            "message": "I need some more details before I can generate high-quality BRD and SRC documents.",
            "summary_of_understanding": analysis.get("summary_of_understanding"),
            "missing_areas": analysis.get("missing_areas", []),
            "clarifying_questions": analysis.get("clarifying_questions", []),
            "next_action": "Please answer the clarifying questions and send another message "
                           "(or send force_generate=true to generate with what we have)."
        }), 200), False

    full_context = get_project_context(project_id)
    if not full_context:
        return (jsonify({"error": "No requirement text available to generate documents from"}), 400), False

    # start the long job in the background and answer immediately -> no gateway timeout / 502
    _set_job(project_id, "running")
    app = current_app._get_current_object()
    try:
        threading.Thread(target=_generation_worker, args=(app, project_id, full_context), daemon=True).start()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Could not start generation thread: {e}")
        _set_job(project_id, "failed", error=str(e))
        return (jsonify({"error": "Failed to start document generation", "details": str(e)}), 500), False

    return (jsonify({
        "status": "generation_started",
        "message": "Your requirements were received. BRD and SRC generation has started and takes a few minutes. "
                   "Send the same message again every few seconds to check - when it is finished the "
                   "documents are returned.",
        "summary_of_understanding": analysis.get("summary_of_understanding"),
    }), 202), True


# ======================================================================
# 14. ENDPOINT 2 - Word download links
#     GET /documentation/BRD-SRC/<project_id>
#         -> returns {"brd_download_link": ..., "src_download_link": ...}
#     GET /documentation/download/<doc_type>/<project_id>
#         -> builds the Word file on demand from the saved JSON and streams it
#            (no dependency on local disk, so it works on Cloud Run)
# ======================================================================
@documents_blueprint.route('/documentation/BRD-SRC/<int:project_id>', methods=['GET'])
def download_brd_src_documentation(project_id: int):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found", "project_id": project_id}), 404

    links = {}
    for doc_type, key in [("BRD", "brd_download_link"), ("SRC", "src_download_link")]:
        doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType=doc_type).first()
        if not doc:
            return jsonify({"error": f"{doc_type} not found for this project. Run requirements-intake first."}), 404
        links[key] = url_for('documents.download_single_document',
                             doc_type=doc_type, project_id=project_id, _external=True)

    return jsonify(links), 200


@documents_blueprint.route('/documentation/download/<string:doc_type>/<int:project_id>', methods=['GET'])
def download_single_document(doc_type, project_id):
    project, doc, doc_type, err = _find_document(doc_type, project_id)
    if err:
        return err

    try:
        content = json.loads(doc.DocumentContent)
        diagrams = _diagrams_for_docx(project_id) if doc_type == "SRC" else None
        file_path, file_name = _build_word_file(doc_type, content, project, diagrams)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to build {doc_type} Word file: {e}")
        return jsonify({
            "error": "Failed to parse the stored document or create the Word file.",
            "details": str(e)
        }), 500

    return send_file(
        file_path,
        as_attachment=True,
        download_name=file_name,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


# kept so older code that imported the first function name keeps working (no second route)
download_brd_src = download_brd_src_documentation


# ======================================================================
# 15. ENDPOINT 3 - edit a generated BRD / SRC
#     GET /documentation/edit/<doc_type>/<project_id>
#         -> returns the stored document JSON (content + sections) so the frontend
#            can show it in an editor / user view. For SRC also returns diagrams
#            with editable "blocks" (edit only block content, not the whole diagram).
#     PUT /documentation/edit/<doc_type>/<project_id>
#         Body: {
#           "content": { ...the edited document JSON... },   # optional if only diagrams
#           "diagrams": [ { "DiagramID"| "DiagramType", "blocks": [{"key":"content","value":"..."}] } ]  # SRC only
#         }
#         -> saves the edited JSON / diagram block content, validates by building the Word file
#            and returns download link + updated content + diagrams (with blocks)
#     doc_type : BRD or SRC
# ======================================================================
def _ordered_json(payload, status=200):
    """JSON response that keeps the key order exactly as stored.
    (Flask's jsonify sorts keys alphabetically, which scrambles the sections, the table
    columns and the fields of every item - and the scrambled copy would then be saved back.)"""
    return Response(json.dumps(payload, ensure_ascii=False, sort_keys=False),
                    status=status, mimetype="application/json")


def _full_editable_content(doc_type, content, project):
    """Everything that appears in the Word file, as one ordered JSON object:
    Document Control, Revision History, Review and Sign-off (these three are generated from
    the project when not stored yet) followed by every stored section in its stored order."""
    control = content.get("Document Control") if isinstance(content.get("Document Control"), dict) else {}
    version = str(control.get("Version") or "1.0")
    author = str(control.get("Author") or ("Business Analyst" if doc_type == "BRD" else "Systems Analyst"))
    today = str(datetime.now().date())

    full = {}
    if control:
        full["Document Control"] = control
    revision = content.get("Revision History")
    full["Revision History"] = revision if isinstance(revision, list) and revision \
        else default_revision_history(version, today, author)
    signoff = content.get("Review and Sign-off")
    full["Review and Sign-off"] = signoff if isinstance(signoff, list) and signoff \
        else default_signoff(project)
    for key, value in content.items():
        if key not in FRONT_MATTER_KEYS:
            full[key] = value
    return full


def _section_type(value):
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "text"


def _load_diagrams(project_id, for_editor=False):
    """Load diagrams for a project.
    When for_editor=True, each diagram is returned with an editable 'blocks' array
    so the frontend can show / edit only the diagram content (not the whole diagram object).
    """
    rows = SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all()
    result = []
    for d in rows:
        item = {
            "DiagramID": d.DiagramID,
            "DiagramType": d.DiagramType,
            "DiagramName": d.DiagramName,
            "DiagramData": d.DiagramData,
        }
        if for_editor:
            # Single editable block containing the full diagram source.
            # Frontend edits only block content; structure (type/name) stays intact.
            item["blocks"] = [
                {
                    "key": "content",
                    "type": "text",
                    "value": d.DiagramData or "",
                }
            ]
        result.append(item)
    return result


def _apply_diagram_block_updates(project_id, diagrams_payload):
    """Update only the content of diagram blocks (DiagramData).
    Accepts a list of objects that may contain:
      - DiagramID (preferred) or DiagramType
      - blocks: [{ "key": "content", "value": "...new source..." }]
      - or DiagramData / content directly
    Returns the updated diagram list (editor format).
    """
    if not isinstance(diagrams_payload, list):
        return _load_diagrams(project_id, for_editor=True)

    for item in diagrams_payload:
        if not isinstance(item, dict):
            continue
        diagram = None
        did = item.get("DiagramID")
        if did is not None:
            diagram = SystemArchitectureDiagram.query.filter_by(
                ProjectID=project_id, DiagramID=did
            ).first()
        if diagram is None and item.get("DiagramType"):
            diagram = SystemArchitectureDiagram.query.filter_by(
                ProjectID=project_id, DiagramType=item["DiagramType"]
            ).first()
        if diagram is None:
            continue

        new_data = None
        blocks = item.get("blocks")
        if isinstance(blocks, list):
            for b in blocks:
                if isinstance(b, dict) and b.get("key") in (None, "content", "DiagramData"):
                    if "value" in b:
                        new_data = b["value"]
                        break
        if new_data is None and "DiagramData" in item:
            new_data = item["DiagramData"]
        if new_data is None and "content" in item:
            new_data = item["content"]

        if new_data is not None and isinstance(new_data, str):
            diagram.DiagramData = new_data

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return _load_diagrams(project_id, for_editor=True)


@documents_blueprint.route('/documentation/edit/<string:doc_type>/<int:project_id>', methods=['GET'])
def get_editable_document(doc_type, project_id):
    project, doc, doc_type, err = _find_document(doc_type, project_id)
    if err:
        return err

    try:
        stored = json.loads(doc.DocumentContent)
        if not isinstance(stored, dict):
            raise ValueError("stored document is not a JSON object")
    except Exception as e:  # noqa: BLE001
        logger.error(f"Stored {doc_type} is not valid JSON: {e}")
        return jsonify({"error": "Stored document could not be read", "details": str(e)}), 500

    content = _full_editable_content(doc_type, stored, project)
    payload = {
        "project_id": project_id,
        "doc_type": doc_type,
        "document_title": doc.DocumentTitle,
        "last_modified": str(doc.LastModifiedDate) if doc.LastModifiedDate else None,
        # every section that is in the Word file, in document order - all of it editable
        "content": content,
        # same data as an ordered array (handy for rendering one editor block per section)
        "sections": [{"key": k, "type": _section_type(v), "value": v} for k, v in content.items()],
    }
    if doc_type == "SRC":
        # diagrams are appended to the SRC Word file automatically.
        # Returned with editable "blocks" so the frontend can edit only block content
        # (not the whole diagram structure) in the same endpoint response.
        payload["diagrams"] = _load_diagrams(project_id, for_editor=True)
    return _ordered_json(payload, 200)


@documents_blueprint.route('/documentation/edit/<string:doc_type>/<int:project_id>', methods=['PUT'])
def update_edited_document(doc_type, project_id):
    """Body: {"content": {...}}
    Sections that are NOT sent keep their stored value (so a partial payload can never delete content).
    To delete a section on purpose send it as null. Send {"replace": true} to replace the whole document."""
    logger.info("PUT edit: raw doc_type=%r project_id=%r", doc_type, project_id)

    project, doc, doc_type, err = _find_document(doc_type, project_id)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    incoming = data.get("content")
    # content is required unless the caller is only updating diagram blocks
    diagrams_incoming = data.get("diagrams")
    only_diagrams = isinstance(diagrams_incoming, list) and (not isinstance(incoming, dict) or not incoming)

    if not only_diagrams and (not isinstance(incoming, dict) or not incoming):
        return jsonify({"error": "Please send the edited document as a non-empty JSON object in the 'content' field "
                                 "(or send 'diagrams' to update diagram blocks only)"}), 400
    replace = bool(data.get("replace", False))

    try:
        stored = json.loads(doc.DocumentContent) if doc.DocumentContent else {}
        if not isinstance(stored, dict):
            stored = {}
    except Exception:  # noqa: BLE001
        stored = {}

    if only_diagrams:
        content = dict(stored)
    elif replace:
        content = dict(incoming)
    else:
        content = dict(stored)           # keeps the stored order
        for key, value in incoming.items():
            if value is None:
                content.pop(key, None)   # explicit delete
            else:
                content[key] = value     # existing key keeps its position, new key goes to the end

    # Apply diagram block content updates (SRC only) BEFORE building the Word file
    editor_diagrams = None
    if doc_type == "SRC":
        try:
            if isinstance(diagrams_incoming, list):
                editor_diagrams = _apply_diagram_block_updates(project_id, diagrams_incoming)
            else:
                editor_diagrams = _load_diagrams(project_id, for_editor=True)
        except Exception as e:  # noqa: BLE001
            logger.error(f"Failed to update diagram blocks: {e}")
            return jsonify({"error": "Failed to update diagram block content.", "details": str(e)}), 500

    # Build the Word file first as a validity check - if it fails, the stored document is left untouched.
    # The file lives in /tmp only; the download link below rebuilds it on demand.
    try:
        diagrams_for_docx = None
        if doc_type == "SRC":
            diagrams_for_docx = [
                {"DiagramType": d["DiagramType"], "DiagramData": d["DiagramData"]}
                for d in (editor_diagrams or [])
            ]
        _build_word_file(doc_type, content, project, diagrams_for_docx)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to build edited {doc_type} Word file: {e}")
        return jsonify({"error": "Failed to create the Word file from the edited content.", "details": str(e)}), 500

    try:
        doc.DocumentContent = json.dumps(content, ensure_ascii=False)
        doc.LastModifiedDate = datetime.now().date()
        db.session.commit()
    except Exception as e:  # noqa: BLE001
        db.session.rollback()
        logger.error(f"Failed to save edited {doc_type}: {e}")
        return jsonify({"error": "Failed to save the edited document.", "details": str(e)}), 500

    # ?v=<timestamp> stops the browser showing an older cached copy
    link = url_for('documents.download_single_document',
                   doc_type=doc_type, project_id=project_id, _external=True) + f"?v={int(datetime.now().timestamp())}"
    full_content = _full_editable_content(doc_type, content, project)
    response_payload = {
        "message": f"{doc_type} updated successfully",
        "project_id": project_id,
        "doc_type": doc_type,
        "download_link": link,
        "content": full_content,
        "sections": [{"key": k, "type": _section_type(v), "value": v} for k, v in full_content.items()],
    }
    if doc_type == "SRC":
        # same endpoint returns the (possibly modified) diagrams with blocks
        response_payload["diagrams"] = editor_diagrams or _load_diagrams(project_id, for_editor=True)
    return _ordered_json(response_payload, 200)