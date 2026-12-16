# #content.py
# import logging
# from flask import Blueprint, request, jsonify, send_file, url_for
# from datetime import datetime
# import ast
# import re
# import json
# import os
# import shutil

# from services_v2 import openai_response, format_mermaid_syntax, create_word_file
# from models import db, Project, Documentation, SystemArchitectureDiagram, Conversation

# # Set up logging
# logger = logging.getLogger(__name__)

# content_blueprint = Blueprint('content', __name__)


# def process_user_stories(user_story_data):
#     output_lines = []
#     epics = user_story_data.get("epics", [])

#     # Add the section title without a bullet
#     output_lines.append("\n\n")

#     for i, epic in enumerate(epics, start=1):
#         epic_title = epic.get("epic", "")
#         output_lines.append(f"### Epic {epic_title}\n")

#         details = epic.get("details", {})
#         user_stories = details.get("user_stories", [])

#         for j, story in enumerate(user_stories, start=1):
#             user_story_text = story.get("user_story", "")
#             output_lines.append(f"#### User Story {i}.{j}\n")
#             output_lines.append(f"**{user_story_text}**\n")
#             output_lines.append("**Acceptance Criteria:**\n")

#             acceptance_criteria = story.get("acceptance_criteria", [])
#             for criterion in acceptance_criteria:
#                 output_lines.append(f"- {criterion}\n")
#             output_lines.append("\n")  # Add a blank line after each user story

#     return "".join(output_lines)
# def post_process_functional_requirements(markdown: str) -> str:
#     """
#     Post-processes the Functional Requirements markdown to produce a simplified format.
#     Converts:
#       - Lines with 'o epic:' to "Epic X: [Epic Title]"
#       - Lines with 'o user_story:' to "• User Story X.Y: [User Story Text]"
#       - The acceptance criteria marker to "Acceptance Criteria:" and bullet lines accordingly.
#     """
#     # print("post_process_functional_requirements")
#     new_lines = []
#     lines = markdown.splitlines()
#     for i, line in enumerate(lines):
#         line = line.strip()
#         # Convert epic lines (assume they start with "o  epic:" or "- **epic**:")
#         m_epic = re.match(r"(?i)^(?:[-o]\s*)?\*\*epic\*\*:\s*(\d+\.\s*(.+))", line)
#         if m_epic:
#             epic_text = m_epic.group(1).strip()
#             new_lines.append(f"Epic {epic_text}")
#             continue
#         # Convert user_story lines
#         m_story = re.match(r"(?i)^(?:[-o]\s*)?\*\*user_story\*\*:\s*(\d+\.\d+\.\s*(.+))", line)
#         if m_story:
#             story_text = m_story.group(1).strip()
#             new_lines.append(f"• User Story {story_text}")
#             continue
#         # Convert acceptance criteria marker
#         m_accept = re.match(r"(?i)^(?:[-o]\s*)?\*\*acceptance_criteria\*\*:", line)
#         if m_accept:
#             new_lines.append("    Acceptance Criteria:")
#             continue
#         # Convert bullet markers (assuming acceptance criteria bullet points start with "" or "-")
#         m_bullet = re.match(r"(?i)^(?:[-]\s*)(.+)", line)
#         if m_bullet:
#             new_lines.append(f"       - {m_bullet.group(1).strip()}")
#             continue
#         # Otherwise, add the line unchanged.
#         new_lines.append(line)
#     return "\n".join(new_lines)

# def safe_parse_json(content: str):
#     """
#     Attempts to convert a string with curly quotes to a Python dictionary.
#     Replaces curly quotes with standard quotes and uses ast.literal_eval.
#     """
#     fixed_content = (
#         content.replace("‘", "'")
#                .replace("’", "'")
#                .replace("“", "\"")
#                .replace("”", "\"")
#     )
#     try:
#         return json.loads(fixed_content)
#     except Exception as e:
#         logger.error(f"safe_parse_json error: {e}")
#         return None



# def convert_srs_json_to_html(srs_json: dict) -> str:
#     """
#     Converts the SRS JSON into an HTML string with numbered main sections and subheadings.
#     Main sections use <h2> headings with inline styling and sub-sections use <h2> headings as well.
#     """
#     html_content = ""
#     sections_order = [
#         ("1", "Introduction"),
#         ("2", "Solution Summary"),
#         ("3", "Users Definition"),
#         ("4", "Scope of the Project"),
#         ("5", "Functional Requirements"),
#         ("6", "Non-Functional Requirements (NFRs)"),
#         ("7", "Technology Architecture"),
#         ("8", "Admin and Super Admin Features"),
#         ("9", "System Features"),
#         ("10", "Technical Requirements"),
#         ("11", "Application Design")
#     ]
#     for sec_num, section in sections_order:
#         if section in srs_json:
#             html_content += f"<h2 style='color: #791376;'>{sec_num}. {section}</h2>\n\n"
#             content = srs_json[section]
#             if isinstance(content, str) and content.strip().startswith("{"):
#                 parsed = safe_parse_json(content)
#                 if parsed is not None:
#                     content = parsed
#             if isinstance(content, dict):
#                 sub_index = 1
#                 for sub_heading, sub_content in content.items():
#                     html_content += f"<h2 style='color: #791376;'>{sec_num}.{sub_index} {sub_heading}</h2>\n\n"
#                     if isinstance(sub_content, (dict, list)):
#                         html_content += convert_json_to_markdown(sub_content) + "\n"
#                     else:
#                         html_content += f"{sub_content}\n\n"
#                     sub_index += 1
#             elif isinstance(content, list):
#                 for item in content:
#                     if isinstance(item, (dict, list)):
#                         html_content += convert_json_to_markdown(item) + "\n"
#                     else:
#                         html_content += f"- {item}\n"
#                 html_content += "\n"
#             else:
#                 html_content += f"{content}\n\n"
#     return html_content

# def convert_json_to_markdown(json_obj, indent: int = 0) -> str:
#     """
#     Recursively converts a JSON object into a Markdown string.
#     Dictionary keys are rendered in bold and list items become bullet points.
#     """
#     markdown = ""
#     indent_space = " " * (indent * 2)
#     if isinstance(json_obj, dict):
#         for key, value in json_obj.items():
#             markdown += f"{indent_space}- **{key}**: "
#             if isinstance(value, (dict, list)):
#                 markdown += "\n" + convert_json_to_markdown(value, indent=indent + 1)
#             else:
#                 markdown += f"{value}\n"
#     elif isinstance(json_obj, list):
#         for item in json_obj:
#             if isinstance(item, (dict, list)):
#                 markdown += convert_json_to_markdown(item, indent=indent)
#             else:
#                 markdown += f"{indent_space}- {item}\n"
#     else:
#         markdown += f"{indent_space}{json_obj}\n"
#     return markdown


# def convert_srs_json_to_markdown(srs_json: dict) -> str:
#     markdown = ""
#     sections_order = [
#         "Introduction",
#         "Solution Summary",
#         "Users Definition",
#         "Scope of the Project",
#         "Functional Requirements",
#         "Non-Functional Requirements (NFRs)",
#         "Technology Architecture",
#         "Admin and Super Admin Features",
#         "System Features",
#         "Technical Requirements",
#         "Application Design"
#     ]

#     for section in sections_order:
#         if section in srs_json:
#             markdown += f"## {section}\n\n"
#             content = srs_json[section]

#             # Special handling for the Introduction section
#             if section == "Introduction" and isinstance(content, dict):
#                 print("----------------in intro-------------------")
#                 # Predefined expected keys and their regex patterns.
#                 patterns = {
#                     "Document Purpose": re.compile(r"(?i)document\s+purpose"),
#                     "Vision": re.compile(r"(?i)^vision$"),
#                     "About the Client": re.compile(r"(?i)about\s+the\s+client"),
#                     "Terms and Definitions": re.compile(r"(?i)terms\s+and\s+definitions")
#                 }
#                 found_keys = {}
#                 # Search the Introduction keys using regex.
#                 for key in content:
#                     for expected, pattern in patterns.items():
#                         if pattern.search(key):
#                             found_keys[expected] = key
#                             # print(f"DEBUG: Found key '{key}' matching expected '{expected}'")
#                 sub_index = 1
#                 # Render keys in the predefined order using h2 tags.
#                 for expected in ["Document Purpose", "Vision", "About the Client", "Terms and Definitions"]:
#                     if expected in found_keys:
#                         actual_key = found_keys[expected]
#                         markdown += f"### {expected}\n\n"
#                         value = content[actual_key]
#                         if isinstance(value, (dict, list)):
#                             markdown += convert_json_to_markdown(value) + "\n"
#                         else:
#                             markdown += f"{value}\n\n"
#                         sub_index += 1
#                     else:
#                         print(f"DEBUG: Expected key '{expected}' not found in Introduction.")
#                 # Fallback: Render any additional keys in Introduction not matched above.
#                 for key, value in content.items():
#                     if key not in found_keys.values():
#                         markdown += f"### {key}\n\n"
#                         if isinstance(value, (dict, list)):
#                             markdown += convert_json_to_markdown(value) + "\n"
#                         else:
#                             markdown += f"{value}\n\n"
#                         sub_index += 1

#             # Special handling for the Scope of the Project section
#             elif section == "Scope of the Project":
#                 if isinstance(content, dict):
#                     # Handle In-Scope
#                     if "In-Scope" in content:
#                         markdown += "### In-Scope\n"
#                         in_scope_items = content["In-Scope"]
#                         if isinstance(in_scope_items, list):
#                             for item in in_scope_items:
#                                 markdown += f"- {item}\n"
#                         markdown += "\n"

#                     # Handle Out-of-Scope
#                     if "Out-of-Scope" in content:
#                         markdown += "### Out-of-Scope\n"
#                         out_of_scope_items = content["Out-of-Scope"]
#                         if isinstance(out_of_scope_items, list):
#                             for item in out_of_scope_items:
#                                 markdown += f"- {item}\n"
#                         markdown += "\n"
#                 else:
#                     markdown += f"{content}\n\n"

#             # Handle all other sections normally
#             else:
#                 if isinstance(content, dict):
#                     markdown += convert_json_to_markdown(content) + "\n"
#                 elif isinstance(content, list):
#                     for item in content:
#                         markdown += f"- {item}\n"
#                     markdown += "\n"
#                 else:
#                     markdown += f"{content}\n\n"

#     return markdown
# def extract_json_only(response_text: str) -> str:
#     """
#     Extracts and returns only the JSON part from a response string.
#     First tries to extract JSON from markdown-formatted blocks, then falls back.
#     """
#     match = re.search(r"```json\s*([\s\S]+?)\s*```", response_text)
#     if match:
#         json_text = match.group(1)
#     else:
#         json_match = re.search(r"(\{[\s\S]+\})", response_text)
#         json_text = json_match.group(1) if json_match else response_text
#     start = json_text.find('{')
#     end = json_text.rfind('}')
#     if start != -1 and end != -1:
#         json_text = json_text[start:end + 1].strip()
#     return json_text

# PROMPT_TEMPLATES = {
#     "Mermaid Diagram": (
#         'Generate a low-level Mermaid syntax diagram based on the following project details for a project **{project_title}**.\n'
#         'Ensure the output consists strictly of Mermaid syntax, formatted exactly as shown in the example,\n'
#         'without additional explanations or comments.\n\n'
#         '**Project Information:**\n'
#         '- **Use the questions and answers provided for more information on the project :**\n'
#         '{project_description}\n\n'
#         '**Example Reference Format:**\n'
#         '```mermaid\nflowchart TD\nA[President] --> B[VP of Sales]\nA --> C[VP of Production]\nB --> D[Sales Manager]\nC --> E[Production Manager]\n```\n\n'
#         'Generate the Mermaid diagram using this structure and strictly return only the Mermaid code.\n'
#     ),
#     "System Diagram": (
#         'Generate a low-level, in-detailed syntax-error free end-to-end PlantUML diagram for an enterprise project called **{project_title}**.\n'
#         'Ensure the output consists strictly of PlantUML syntax, formatted exactly.\n\n'
#         '**Project Information:**\n'
#         '- **Use the questions and answers provided for more information on the project :** \n'
#         '{project_description}\n\n'
#         'Generate the PlantUML diagram and strictly return only the PlantUML code.'
#     ),
#     "ERD": (
#         'Generate a low-level, in-detailed syntax-error free end-to-end PlantUML ER Diagram for an enterprise project called **{project_title}**.\n\n'
#         'Ensure the output consists strictly of PlantUML syntax, formatted exactly.\n\n'
#         '**Project Information:**\n'
#         '- **Use the questions and answers provided for more information on the project:**\n'
#         '{project_description}\n\n'
#         '**Database Schema:**\n'
#         'Below is the exact database schema for this project. Use this schema to accurately generate the ER diagram. Ensure that all relationships, foreign keys, and data types are correctly represented.\n\n'
#         '{database_schema}\n\n'
#         'Generate the PlantUML diagram and strictly return only the PlantUML code.'
#     )
# }

# @content_blueprint.route('/generate-all-content/<int:project_id>', methods=['POST'])
# def generate_all_content(project_id: int):
#     # Retrieve project details.
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     # Build project context from conversation data.
#     # conversation = Conversation.query.filter_by(project_id=project_id).first()
#     # project_context = ""
#     # if conversation and conversation.conversation_data:
#     #     for qa in (conversation.conversation_data.get("QA") or conversation.conversation_data.get("conversation") or []):
#     #         project_context += f"Q: {qa.get('Q', '')}\nA: {qa.get('A', '')}\n"
#     # if not project_context.strip():
#     #     project_context = ("No clarifying Q&A data was provided. Please use the project details and your domain knowledge "
#     #                        "to generate comprehensive content for each section.")
#     # Build project context from conversation data.

#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     project_context = ""
#     if conversation and conversation.conversation_data:

#     # Support both keys for backward compatibility
#         qa_list = (
#         conversation.conversation_data.get("conversation")
#         or conversation.conversation_data.get("QA")
#         or []
#     )
#     for qa in qa_list:
#         q = qa.get("Q", "") or qa.get("question", "")
#         a = qa.get("A", "") or qa.get("answer", "")
#         if q or a:
#             project_context += f"Q: {q}\nA: {a}\n\n"
#             if not project_context.strip():
#                 project_context = (
#         "No clarifying Q&A data was provided. Please use the project details "
#         "and your domain knowledge to generate comprehensive content for each section."
#     )
#     # STEP 1: Generate User Stories if not already present.
#     user_stories_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="User Stories").first()
#     if not user_stories_doc:
#         us_prompt = (
#             f"Project Conversation Context:\n{project_context}\n\n"
#             "Analyze the above conversation context to determine the type of application being developed (e.g., mobile app, website, desktop app, AI service, etc.).\n\n"
#             "Generate a comprehensive and detailed set of epics and user stories that capture the major functionalities of the application. "
#             "Within each epic, list at least 2-3 user stories or more that describe specific functionalities, each with a detailed list of acceptance criteria (at least 3 criteria per user story) that define the conditions for successful implementation.\n\n"
#             "Ensure the output includes at least 10 or more robust epics covering both core and domain-specific features. "
#             "Consider including the following generic epics as applicable:\n"
#             "- For mobile-based projects: Authentication, UI/UX Designs, Communication & Engagement, Security & Compliance, Performance Tracking & Analytics.\n"
#             "- For web-based projects: Authentication, Admin Panel, UI/UX Designs, SEO Integration, Security & Compliance, Performance Tracking & Analytics.\n\n"
#             "Additionally, include any extra functionalities or domain-specific features that are relevant based on the conversation context. "
#             "Ensure that the following mandatory functionalities are covered: User Authentication (including account creation/registration and login), Forgotten Password, Database Management, and Backend Architecture Design.\n\n"
#             "Return only a valid JSON object with a key 'epics' mapping to an array of epic objects, each with keys 'epic', and 'details' (which includes a key 'user_stories' as an array). Do not output any additional text, markdown formatting, or commentary."
#             "Return only a valid JSON object using standard double quotes. Do not include any markdown formatting, extra text, or commentary."
#         )
#         us_response_text = openai_response(us_prompt)
#         logger.info("User stories response: %s", us_response_text)
#         if not us_response_text:
#             return jsonify({"error": "No response received from OpenAI for user stories."}), 500

#         us_response_text = us_response_text.strip()
#         json_text = extract_json_only(us_response_text)
#         try:
#             us_response = json.loads(json_text)
#         except json.JSONDecodeError:
#             return jsonify({
#                 "error": "Failed to parse user stories from OpenAI response as JSON",
#                 "raw_response": us_response_text
#             }), 500

#         # Add numbering to user stories.
#         epics = us_response.get("epics", [])
#         for i, epic in enumerate(epics, start=1):
#             epic_title = epic.get("epic", "")
#             epic["epic"] = f"{i}. {epic_title}"
#             user_stories = epic.get("details", {}).get("user_stories", [])
#             for j, us in enumerate(user_stories, start=1):
#                 us_text = us.get("user_story", "")
#                 us["user_story"] = f"{i}.{j}. {us_text}"
#         # Save user stories.
#         new_us_doc = Documentation(
#             ProjectID=project_id,
#             DocumentType="User Stories",
#             ProjectName=project.ProjectName,
#             DocumentTitle=f"User Stories for {project.ProjectName}",
#             DocumentContent=json.dumps(us_response),
#             CreatedDate=datetime.now(),
#             LastModifiedDate=datetime.now()
#         )
#         db.session.add(new_us_doc)
#         db.session.commit()
#         user_stories_doc = new_us_doc

#     try:
#         user_stories_data = json.loads(user_stories_doc.DocumentContent)
#         user_stories_instructions = "Output exactly the text: <<USER_STORIES_PLACEHOLDER>> for the 'Epic, User Stories and Acceptance Criteria' subsection."
#     except Exception as e:
#         logger.error("Error parsing user stories: %s", e)
#         user_stories_instructions = (
#             "Generate a comprehensive and detailed set of epics, user stories, and acceptance criteria that capture the major functionalities of the application. "
#             "Include at least 10 robust epics covering both core and domain-specific features."
#         )
#         user_stories_data = None

#     # STEP 2: Generate Diagrams.
#     for content_type, prompt_template in PROMPT_TEMPLATES.items():
#         if content_type in ["Mermaid Diagram", "ERD", "System Diagram", "Data Flow Diagram", "Sequence Diagram"]:
#             formatted_prompt = prompt_template.format(
#                 project_title=project.ProjectName,
#                 project_description=project_context,
#                 database_schema="Your database schema here"
#             )
#             generated_content = openai_response(formatted_prompt)
#             if content_type == "Mermaid Diagram":
#                 diagram_data = format_mermaid_syntax(generated_content)
#             else:
#                 diagram_data = generated_content
#             SystemArchitectureDiagram.query.filter_by(
#                 ProjectID=project.ProjectID, DiagramType=content_type
#             ).delete(synchronize_session=False)
#             diagram = SystemArchitectureDiagram(
#                 ProjectID=project.ProjectID,
#                 DiagramName=f"{content_type} for {project.ProjectName}",
#                 DiagramType=content_type,
#                 DiagramData=diagram_data,
#                 CreatedDate=datetime.now()
#             )
#             db.session.add(diagram)
#     db.session.commit()

#     # STEP 3: Generate SRS Content.
#     srs_prompt = f"""
# You are a business analyst tasked with creating a comprehensive Software Requirements Specification (SRS) document for the project **{project.ProjectName}**.
# Use the information below as your starting point. If clarifying Q&A data is provided, incorporate those details; if not, rely on the project context and your domain expertise to fill in missing information.

# Project Context:
# {project_context}

# Generate the SRS document with the following sections. For each section, include detailed, context-specific information:

# 1. Introduction:
#    - **Document Purpose:** The purpose of the Software Requirements Specification (SRS) is to document the business, technical, and overall software requirements for the **{project.ProjectName}** and define the scope and the intended audience. Explain why this SRS is created, outlining the project's objectives and the problem it solves.
#    - **Vision:** Describe the product vision, including key benefits, value propositions, and long-term goals. Let vision be in a paragraph format.
#    - **About the Client:** Provide specific details about the client's background, mission, and unique selling points. Let about the client be in a paragraph format.
#    - **Terms and Definitions:** Include a glossary of key terms, acronyms, and technical definitions.
# 2. Solution Summary:
#    - Provide a cohesive explanation of the proposed solution, highlighting unique features and strategic benefits.
# 3. Users Definition:
#     Provide a concise bullet list for the Users Definition section. Each bullet should contain only the role name and a brief description of its primary function. Format it as:
#     Role Name: Brief description
#     For example:
#     SysAdmin: Interface to manage service categories and questions.
#     Do not include additional details such as characteristics, access levels, or example workflows.
# 4. Scope of the Project:
#    - **In-Scope:** List features and functionalities that are included, referencing specific project details.
#    - **Out-of-Scope:** Clearly state what is excluded.
# 5. Functional Requirements:
#    - **Epic, User Stories and Acceptance Criteria:** {user_stories_instructions}
# 6. Non-Functional Requirements (NFRs):
#    - Include detailed information on usability, performance, security, reliability, and other non-functional aspects.
# 7. Technology Architecture:
#    - **Entity Relationship Diagram (ERD):** Provide or describe the relationships between key entities.
#    - **External Interface Requirements:** Specify how the system interacts with external systems.
# 8. Admin and Super Admin Features:
#    - Provide a detailed breakdown of administrative functionalities.
# 9. System Features:
#    - Enumerate core system functionalities, workflows, and user interactions.
# 10. Technical Requirements:
#     - Outline technical constraints, supported platforms, and scalability considerations.
# 11. Application Design:
#     - Describe the overall design, including architectural diagrams, module breakdowns, and UI/UX considerations.

# Return the result as a valid JSON object using only double quotes without curly quotes in keys corresponding to each section title. Do not include any extra commentary or keys.
#     """
#     srs_response_text = openai_response(srs_prompt)

#     srs_raw = srs_response_text.strip()
#     if srs_raw.startswith("```"):
#          srs_raw = "\n".join(srs_raw.splitlines()[1:-1]).strip()
#     srs_raw = extract_json_only(srs_raw)
#     try:
#          srs_content = json.loads(srs_raw)
#     except json.JSONDecodeError:
#          return jsonify({
#               "error": "Failed to parse OpenAI response as JSON",
#               "raw_response": srs_response_text
#          }), 500

#     # Integrate processed user stories into the SRS content.

#     if user_stories_doc and user_stories_data is not None:
#          formatted_user_stories = process_user_stories(user_stories_data)
#          if "Functional Requirements" in srs_content:
#               fr_section = srs_content["Functional Requirements"]
#               if isinstance(fr_section, dict):
#                    for key, value in fr_section.items():
#                         if isinstance(value, str) and "<<USER_STORIES_PLACEHOLDER>>" in value:
#                              fr_section[key] = formatted_user_stories
#               elif isinstance(fr_section, str) and "<<USER_STORIES_PLACEHOLDER>>" in fr_section:
#                    srs_content["Functional Requirements"] = formatted_user_stories
#          else:
#               srs_content["Functional Requirements"] = {"Epic, User Stories and Acceptance Criteria": formatted_user_stories}

#     Documentation.query.filter_by(ProjectID=project_id, DocumentType="SRS").delete()
#     new_srs_document = Documentation(
#          ProjectID=project_id,
#          DocumentType="SRS",
#          ProjectName=project.ProjectName,
#          DocumentTitle=f"SRS for {project.ProjectName}",
#          DocumentContent=json.dumps(srs_content),
#          CreatedDate=datetime.now(),
#          LastModifiedDate=datetime.now()
#     )
#     db.session.add(new_srs_document)
#     db.session.commit()

#     return jsonify({
#          "message": "All content (user stories, diagrams, SRS) generated and saved successfully",
#          "srs": srs_content
#     }), 200

# @content_blueprint.route('/get-user-story/<int:project_id>', methods=['GET'])
# def get_user_stories(project_id: int):
#     user_story_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="User Stories").first()
#     if not user_story_doc:
#         return jsonify({"error": "User stories not found for this project"}), 404
#     try:
#         user_stories = json.loads(user_story_doc.DocumentContent)
#     except Exception as e:
#         logger.error("Error parsing stored user stories: %s", e)
#         return jsonify({"error": "Failed to parse stored user stories", "details": str(e)}), 500
#     return jsonify({"data": user_stories}), 200

# @content_blueprint.route('/documentation/SRS/<int:project_id>', methods=['GET'])
# def download_srs_documentation(project_id: int):
#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     srs_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="SRS").first()
#     if not srs_doc:
#         return jsonify({"error": "SRS content not found for this project"}), 404

#     try:
#         srs_json = json.loads(srs_doc.DocumentContent)
#     except Exception as e:
#         logger.error("Error parsing stored SRS content: %s", e)
#         return jsonify({"error": "Failed to parse stored SRS content", "details": str(e)}), 500

#     # Convert the SRS JSON to Markdown.
#     markdown_content = convert_srs_json_to_markdown(srs_json)
#     # Post-process the Functional Requirements section.
#     markdown_content = post_process_functional_requirements(markdown_content)

#     diagrams = []
#     for record in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all():
#         diagrams.append({
#             "DiagramType": record.DiagramType,
#             "DiagramData": record.DiagramData
#         })

#     output_dir = os.path.join(os.getcwd(), "temp")
#     os.makedirs(output_dir, exist_ok=True)
#     file_name = f"SRS_{project.ProjectName}_{project.ProjectID}.docx"
#     file_path = os.path.join(output_dir, file_name)

#     try:
#         # print("start creating Word file")
#         create_word_file(
#             file_path=file_path,
#             title=f"SRS for {project.ProjectName}",
#             content=markdown_content,
#             project_title=project.ProjectName,
#             diagrams=diagrams,
#             project_id=project.ProjectID
#         )
#     except Exception as e:
#         logger.error("Error creating Word document: %s", e)
#         return jsonify({"error": "Failed to create Word document", "details": str(e)}), 500

#     static_dir = os.path.join(os.getcwd(), "static")
#     os.makedirs(static_dir, exist_ok=True)
#     static_file_path = os.path.join(static_dir, file_name)
#     try:
#         shutil.copy(file_path, static_file_path)
#     except Exception as e:
#         logger.error("Error copying file to static directory: %s", e)
#         return jsonify({"error": "Failed to copy file to static directory", "details": str(e)}), 500

#     download_link = url_for('static', filename=file_name, _external=True)
#     return jsonify({"download_link": download_link}), 200


#content.py
import logging
from flask import Blueprint, request, jsonify, send_file, url_for
from datetime import datetime
import ast
import re
import json
import os
import shutil

from services_v2 import openai_response, format_mermaid_syntax, create_word_file
from models import db, Project, Documentation, SystemArchitectureDiagram, Conversation

# Set up logging
logger = logging.getLogger(__name__)

content_blueprint = Blueprint('content', __name__)


def process_user_stories(user_story_data):
    output_lines = []
    epics = user_story_data.get("epics", [])

    # Add the section title without a bullet
    output_lines.append("\n\n")

    for i, epic in enumerate(epics, start=1):
        epic_title = epic.get("epic", "")
        output_lines.append(f"### Epic {epic_title}\n")

        details = epic.get("details", {})
        user_stories = details.get("user_stories", [])

        for j, story in enumerate(user_stories, start=1):
            user_story_text = story.get("user_story", "")
            output_lines.append(f"#### User Story {i}.{j}\n")
            output_lines.append(f"**{user_story_text}**\n")
            output_lines.append("**Acceptance Criteria:**\n")

            acceptance_criteria = story.get("acceptance_criteria", [])
            for criterion in acceptance_criteria:
                output_lines.append(f"- {criterion}\n")
            output_lines.append("\n")  # Add a blank line after each user story

    return "".join(output_lines)
def post_process_functional_requirements(markdown: str) -> str:
    """
    Post-processes the Functional Requirements markdown to produce a simplified format.
    Converts:
      - Lines with 'o epic:' to "Epic X: [Epic Title]"
      - Lines with 'o user_story:' to "• User Story X.Y: [User Story Text]"
      - The acceptance criteria marker to "Acceptance Criteria:" and bullet lines accordingly.
    """
    # print("post_process_functional_requirements")
    new_lines = []
    lines = markdown.splitlines()
    for i, line in enumerate(lines):
        line = line.strip()
        # Convert epic lines (assume they start with "o  epic:" or "- **epic**:")
        m_epic = re.match(r"(?i)^(?:[-o]\s*)?\*\*epic\*\*:\s*(\d+\.\s*(.+))", line)
        if m_epic:
            epic_text = m_epic.group(1).strip()
            new_lines.append(f"Epic {epic_text}")
            continue
        # Convert user_story lines
        m_story = re.match(r"(?i)^(?:[-o]\s*)?\*\*user_story\*\*:\s*(\d+\.\d+\.\s*(.+))", line)
        if m_story:
            story_text = m_story.group(1).strip()
            new_lines.append(f"• User Story {story_text}")
            continue
        # Convert acceptance criteria marker
        m_accept = re.match(r"(?i)^(?:[-o]\s*)?\*\*acceptance_criteria\*\*:", line)
        if m_accept:
            new_lines.append("    Acceptance Criteria:")
            continue
        # Convert bullet markers (assuming acceptance criteria bullet points start with "" or "-")
        m_bullet = re.match(r"(?i)^(?:[-]\s*)(.+)", line)
        if m_bullet:
            new_lines.append(f"       - {m_bullet.group(1).strip()}")
            continue
        # Otherwise, add the line unchanged.
        new_lines.append(line)
    return "\n".join(new_lines)

def safe_parse_json(content: str):
    """
    Attempts to convert a string with curly quotes to a Python dictionary.
    Replaces curly quotes with standard quotes and uses ast.literal_eval.
    """
    fixed_content = (
        content.replace("‘", "'")
               .replace("’", "'")
               .replace("“", "\"")
               .replace("”", "\"")
    )
    try:
        return json.loads(fixed_content)
    except Exception as e:
        logger.error(f"safe_parse_json error: {e}")
        return None



def convert_srs_json_to_html(srs_json: dict) -> str:
    """
    Converts the SRS JSON into an HTML string with numbered main sections and subheadings.
    Main sections use <h2> headings with inline styling and sub-sections use <h2> headings as well.
    """
    html_content = ""
    sections_order = [
        ("1", "Introduction"),
        ("2", "Solution Summary"),
        ("3", "Users Definition"),
        ("4", "Scope of the Project"),
        ("5", "Functional Requirements"),
        ("6", "Non-Functional Requirements (NFRs)"),
        ("7", "Technology Architecture"),
        ("8", "Admin and Super Admin Features"),
        ("9", "System Features"),
        ("10", "Technical Requirements"),
        ("11", "Application Design")
    ]
    for sec_num, section in sections_order:
        if section in srs_json:
            html_content += f"<h2 style='color: #005051;'>{sec_num}. {section}</h2>\n\n"
            content = srs_json[section]
            if isinstance(content, str) and content.strip().startswith("{"):
                parsed = safe_parse_json(content)
                if parsed is not None:
                    content = parsed
            if isinstance(content, dict):
                sub_index = 1
                for sub_heading, sub_content in content.items():
                    html_content += f"<h2 style='color: #005051;'>{sec_num}.{sub_index} {sub_heading}</h2>\n\n"
                    if isinstance(sub_content, (dict, list)):
                        html_content += convert_json_to_markdown(sub_content) + "\n"
                    else:
                        html_content += f"{sub_content}\n\n"
                    sub_index += 1
            elif isinstance(content, list):
                for item in content:
                    if isinstance(item, (dict, list)):
                        html_content += convert_json_to_markdown(item) + "\n"
                    else:
                        html_content += f"- {item}\n"
                html_content += "\n"
            else:
                html_content += f"{content}\n\n"
    return html_content

def convert_json_to_markdown(json_obj, indent: int = 0) -> str:
    """
    Recursively converts a JSON object into a Markdown string.
    Dictionary keys are rendered in bold and list items become bullet points.
    """
    markdown = ""
    indent_space = " " * (indent * 2)
    if isinstance(json_obj, dict):
        for key, value in json_obj.items():
            markdown += f"{indent_space}- **{key}**: "
            if isinstance(value, (dict, list)):
                markdown += "\n" + convert_json_to_markdown(value, indent=indent + 1)
            else:
                markdown += f"{value}\n"
    elif isinstance(json_obj, list):
        for item in json_obj:
            if isinstance(item, (dict, list)):
                markdown += convert_json_to_markdown(item, indent=indent)
            else:
                markdown += f"{indent_space}- {item}\n"
    else:
        markdown += f"{indent_space}{json_obj}\n"
    return markdown


def convert_srs_json_to_markdown(srs_json: dict) -> str:
    markdown = ""
    sections_order = [
        "Introduction",
        "Solution Summary",
        "Users Definition",
        "Scope of the Project",
        "Functional Requirements",
        "Non-Functional Requirements (NFRs)",
        "Technology Architecture",
        "Admin and Super Admin Features",
        "System Features",
        "Technical Requirements",
        "Application Design"
    ]

    for section in sections_order:
        if section in srs_json:
            markdown += f"## {section}\n\n"
            content = srs_json[section]

            # Special handling for the Introduction section
            if section == "Introduction" and isinstance(content, dict):
                print("----------------in intro-------------------")
                # Predefined expected keys and their regex patterns.
                patterns = {
                    "Document Purpose": re.compile(r"(?i)document\s+purpose"),
                    "Vision": re.compile(r"(?i)^vision$"),
                    "About the Client": re.compile(r"(?i)about\s+the\s+client"),
                    "Terms and Definitions": re.compile(r"(?i)terms\s+and\s+definitions")
                }
                found_keys = {}
                # Search the Introduction keys using regex.
                for key in content:
                    for expected, pattern in patterns.items():
                        if pattern.search(key):
                            found_keys[expected] = key
                            # print(f"DEBUG: Found key '{key}' matching expected '{expected}'")
                sub_index = 1
                # Render keys in the predefined order using h2 tags.
                for expected in ["Document Purpose", "Vision", "About the Client", "Terms and Definitions"]:
                    if expected in found_keys:
                        actual_key = found_keys[expected]
                        markdown += f"### {expected}\n\n"
                        value = content[actual_key]
                        if isinstance(value, (dict, list)):
                            markdown += convert_json_to_markdown(value) + "\n"
                        else:
                            markdown += f"{value}\n\n"
                        sub_index += 1
                    else:
                        print(f"DEBUG: Expected key '{expected}' not found in Introduction.")
                # Fallback: Render any additional keys in Introduction not matched above.
                for key, value in content.items():
                    if key not in found_keys.values():
                        markdown += f"### {key}\n\n"
                        if isinstance(value, (dict, list)):
                            markdown += convert_json_to_markdown(value) + "\n"
                        else:
                            markdown += f"{value}\n\n"
                        sub_index += 1

            # Special handling for the Scope of the Project section
            elif section == "Scope of the Project":
                if isinstance(content, dict):
                    # Handle In-Scope
                    if "In-Scope" in content:
                        markdown += "### In-Scope\n"
                        in_scope_items = content["In-Scope"]
                        if isinstance(in_scope_items, list):
                            for item in in_scope_items:
                                markdown += f"- {item}\n"
                        markdown += "\n"

                    # Handle Out-of-Scope
                    if "Out-of-Scope" in content:
                        markdown += "### Out-of-Scope\n"
                        out_of_scope_items = content["Out-of-Scope"]
                        if isinstance(out_of_scope_items, list):
                            for item in out_of_scope_items:
                                markdown += f"- {item}\n"
                        markdown += "\n"
                else:
                    markdown += f"{content}\n\n"

            # Handle all other sections normally
            else:
                if isinstance(content, dict):
                    markdown += convert_json_to_markdown(content) + "\n"
                elif isinstance(content, list):
                    for item in content:
                        markdown += f"- {item}\n"
                    markdown += "\n"
                else:
                    markdown += f"{content}\n\n"

    return markdown
def extract_json_only(response_text: str) -> str:
    """
    Extracts and returns only the JSON part from a response string.
    First tries to extract JSON from markdown-formatted blocks, then falls back.
    """
    match = re.search(r"```json\s*([\s\S]+?)\s*```", response_text)
    if match:
        json_text = match.group(1)
    else:
        json_match = re.search(r"(\{[\s\S]+\})", response_text)
        json_text = json_match.group(1) if json_match else response_text
    start = json_text.find('{')
    end = json_text.rfind('}')
    if start != -1 and end != -1:
        json_text = json_text[start:end + 1].strip()
    return json_text

PROMPT_TEMPLATES = {
    "Mermaid Diagram": (
        'Generate a low-level Mermaid syntax diagram based on the following project details for a project **{project_title}**.\n'
        'Ensure the output consists strictly of Mermaid syntax, formatted exactly as shown in the example,\n'
        'without additional explanations or comments.\n\n'
        '**Project Information:**\n'
        '- **Use the questions and answers provided for more information on the project :**\n'
        '{project_description}\n\n'
        '**Example Reference Format:**\n'
        '```mermaid\nflowchart TD\nA[President] --> B[VP of Sales]\nA --> C[VP of Production]\nB --> D[Sales Manager]\nC --> E[Production Manager]\n```\n\n'
        'Generate the Mermaid diagram using this structure and strictly return only the Mermaid code.\n'
    ),
    "System Diagram": (
        'Generate a low-level, in-detailed syntax-error free end-to-end PlantUML diagram for an enterprise project called **{project_title}**.\n'
        'Ensure the output consists strictly of PlantUML syntax, formatted exactly.\n\n'
        '**Project Information:**\n'
        '- **Use the questions and answers provided for more information on the project :** \n'
        '{project_description}\n\n'
        'Generate the PlantUML diagram and strictly return only the PlantUML code.'
    ),
    "ERD": (
        'Generate a low-level, in-detailed syntax-error free end-to-end PlantUML ER Diagram for an enterprise project called **{project_title}**.\n\n'
        'Ensure the output consists strictly of PlantUML syntax, formatted exactly.\n\n'
        '**Project Information:**\n'
        '- **Use the questions and answers provided for more information on the project:**\n'
        '{project_description}\n\n'
        '**Database Schema:**\n'
        'Below is the exact database schema for this project. Use this schema to accurately generate the ER diagram. Ensure that all relationships, foreign keys, and data types are correctly represented.\n\n'
        '{database_schema}\n\n'
        'Generate the PlantUML diagram and strictly return only the PlantUML code.'
    )
}

@content_blueprint.route('/generate-all-content/<int:project_id>', methods=['POST'])
def generate_all_content(project_id: int):
    # Retrieve project details.
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    # Build project context from conversation data.
    # conversation = Conversation.query.filter_by(project_id=project_id).first()
    # project_context = ""
    # if conversation and conversation.conversation_data:
    #     for qa in (conversation.conversation_data.get("QA") or conversation.conversation_data.get("conversation") or []):
    #         project_context += f"Q: {qa.get('Q', '')}\nA: {qa.get('A', '')}\n"
    # if not project_context.strip():
    #     project_context = ("No clarifying Q&A data was provided. Please use the project details and your domain knowledge "
    #                        "to generate comprehensive content for each section.")
    # Build project context from conversation data.
    
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    project_context = ""
    if conversation and conversation.conversation_data:

    # Support both keys for backward compatibility
        qa_list = (
        conversation.conversation_data.get("conversation")
        or conversation.conversation_data.get("QA")
        or []
    )
    for qa in qa_list:
        q = qa.get("Q", "") or qa.get("question", "")
        a = qa.get("A", "") or qa.get("answer", "")
        if q or a:
            project_context += f"Q: {q}\nA: {a}\n\n"
            if not project_context.strip():
                project_context = (
        "No clarifying Q&A data was provided. Please use the project details "
        "and your domain knowledge to generate comprehensive content for each section."
    )
    # STEP 1: Generate User Stories if not already present.
    user_stories_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="User Stories").first()
    if not user_stories_doc:
        us_prompt = (
            f"Project Conversation Context:\n{project_context}\n\n"
            "Analyze the above conversation context to determine the type of application being developed (e.g., mobile app, website, desktop app, AI service, etc.).\n\n"
            "Generate a comprehensive and detailed set of epics and user stories that capture the major functionalities of the application. "
            "Within each epic, list at least 2-3 user stories or more that describe specific functionalities, each with a detailed list of acceptance criteria (at least 3 criteria per user story) that define the conditions for successful implementation.\n\n"
            "Ensure the output includes at least 10 or more robust epics covering both core and domain-specific features. "
            "Consider including the following generic epics as applicable:\n"
            "- For mobile-based projects: Authentication, UI/UX Designs, Communication & Engagement, Security & Compliance, Performance Tracking & Analytics.\n"
            "- For web-based projects: Authentication, Admin Panel, UI/UX Designs, SEO Integration, Security & Compliance, Performance Tracking & Analytics.\n\n"
            "Additionally, include any extra functionalities or domain-specific features that are relevant based on the conversation context. "
            "Ensure that the following mandatory functionalities are covered: User Authentication (including account creation/registration and login), Forgotten Password, Database Management, and Backend Architecture Design.\n\n"
            "Return only a valid JSON object with a key 'epics' mapping to an array of epic objects, each with keys 'epic', and 'details' (which includes a key 'user_stories' as an array). Do not output any additional text, markdown formatting, or commentary."
            "Return only a valid JSON object using standard double quotes. Do not include any markdown formatting, extra text, or commentary."
        )
        us_response_text = openai_response(us_prompt)
        logger.info("User stories response: %s", us_response_text)
        if not us_response_text:
            return jsonify({"error": "No response received from OpenAI for user stories."}), 500

        us_response_text = us_response_text.strip()
        json_text = extract_json_only(us_response_text)
        try:
            us_response = json.loads(json_text)
        except json.JSONDecodeError:
            return jsonify({
                "error": "Failed to parse user stories from OpenAI response as JSON",
                "raw_response": us_response_text
            }), 500

        # Add numbering to user stories.
        epics = us_response.get("epics", [])
        for i, epic in enumerate(epics, start=1):
            epic_title = epic.get("epic", "")
            epic["epic"] = f"{i}. {epic_title}"
            user_stories = epic.get("details", {}).get("user_stories", [])
            for j, us in enumerate(user_stories, start=1):
                us_text = us.get("user_story", "")
                us["user_story"] = f"{i}.{j}. {us_text}"
        # Save user stories.
        new_us_doc = Documentation(
            ProjectID=project_id,
            DocumentType="User Stories",
            ProjectName=project.ProjectName,
            DocumentTitle=f"User Stories for {project.ProjectName}",
            DocumentContent=json.dumps(us_response),
            CreatedDate=datetime.now(),
            LastModifiedDate=datetime.now()
        )
        db.session.add(new_us_doc)
        db.session.commit()
        user_stories_doc = new_us_doc

    try:
        user_stories_data = json.loads(user_stories_doc.DocumentContent)
        user_stories_instructions = "Output exactly the text: <<USER_STORIES_PLACEHOLDER>> for the 'Epic, User Stories and Acceptance Criteria' subsection."
    except Exception as e:
        logger.error("Error parsing user stories: %s", e)
        user_stories_instructions = (
            "Generate a comprehensive and detailed set of epics, user stories, and acceptance criteria that capture the major functionalities of the application. "
            "Include at least 10 robust epics covering both core and domain-specific features."
        )
        user_stories_data = None

    # STEP 2: Generate Diagrams.
    for content_type, prompt_template in PROMPT_TEMPLATES.items():
        if content_type in ["Mermaid Diagram", "ERD", "System Diagram", "Data Flow Diagram", "Sequence Diagram"]:
            formatted_prompt = prompt_template.format(
                project_title=project.ProjectName,
                project_description=project_context,
                database_schema="Your database schema here"
            )
            generated_content = openai_response(formatted_prompt)
            if content_type == "Mermaid Diagram":
                diagram_data = format_mermaid_syntax(generated_content)
            else:
                diagram_data = generated_content
            SystemArchitectureDiagram.query.filter_by(
                ProjectID=project.ProjectID, DiagramType=content_type
            ).delete(synchronize_session=False)
            diagram = SystemArchitectureDiagram(
                ProjectID=project.ProjectID,
                DiagramName=f"{content_type} for {project.ProjectName}",
                DiagramType=content_type,
                DiagramData=diagram_data,
                CreatedDate=datetime.now()
            )
            db.session.add(diagram)
    db.session.commit()

    # STEP 3: Generate SRS Content.
    srs_prompt = f"""
You are a business analyst tasked with creating a comprehensive Software Requirements Specification (SRS) document for the project **{project.ProjectName}**.
Use the information below as your starting point. If clarifying Q&A data is provided, incorporate those details; if not, rely on the project context and your domain expertise to fill in missing information.

Project Context:
{project_context}

Generate the SRS document with the following sections. For each section, include detailed, context-specific information:

1. Introduction:
   - **Document Purpose:** The purpose of the Software Requirements Specification (SRS) is to document the business, technical, and overall software requirements for the **{project.ProjectName}** and define the scope and the intended audience. Explain why this SRS is created, outlining the project's objectives and the problem it solves.
   - **Vision:** Describe the product vision, including key benefits, value propositions, and long-term goals. Let vision be in a paragraph format.
   - **About the Client:** Provide specific details about the client's background, mission, and unique selling points. Let about the client be in a paragraph format.
   - **Terms and Definitions:** Include a glossary of key terms, acronyms, and technical definitions.
2. Solution Summary:
   - Provide a cohesive explanation of the proposed solution, highlighting unique features and strategic benefits.
3. Users Definition:
    Provide a concise bullet list for the Users Definition section. Each bullet should contain only the role name and a brief description of its primary function. Format it as:
    Role Name: Brief description
    For example:
    SysAdmin: Interface to manage service categories and questions.
    Do not include additional details such as characteristics, access levels, or example workflows.
4. Scope of the Project:
   - **In-Scope:** List features and functionalities that are included, referencing specific project details.
   - **Out-of-Scope:** Clearly state what is excluded.
5. Functional Requirements:
   - **Epic, User Stories and Acceptance Criteria:** {user_stories_instructions}
6. Non-Functional Requirements (NFRs):
   - Include detailed information on usability, performance, security, reliability, and other non-functional aspects.
7. Technology Architecture:
   - **Entity Relationship Diagram (ERD):** Provide or describe the relationships between key entities.
   - **External Interface Requirements:** Specify how the system interacts with external systems.
8. Admin and Super Admin Features:
   - Provide a detailed breakdown of administrative functionalities.
9. System Features:
   - Enumerate core system functionalities, workflows, and user interactions.
10. Technical Requirements:
    - Outline technical constraints, supported platforms, and scalability considerations.
11. Application Design:
    - Describe the overall design, including architectural diagrams, module breakdowns, and UI/UX considerations.

Return the result as a valid JSON object using only double quotes without curly quotes in keys corresponding to each section title. Do not include any extra commentary or keys.
    """
    srs_response_text = openai_response(srs_prompt)

    srs_raw = srs_response_text.strip()
    if srs_raw.startswith("```"):
         srs_raw = "\n".join(srs_raw.splitlines()[1:-1]).strip()
    srs_raw = extract_json_only(srs_raw)
    try:
         srs_content = json.loads(srs_raw)
    except json.JSONDecodeError:
         return jsonify({
              "error": "Failed to parse OpenAI response as JSON",
              "raw_response": srs_response_text
         }), 500

    # Integrate processed user stories into the SRS content.

    if user_stories_doc and user_stories_data is not None:
         formatted_user_stories = process_user_stories(user_stories_data)
         if "Functional Requirements" in srs_content:
              fr_section = srs_content["Functional Requirements"]
              if isinstance(fr_section, dict):
                   for key, value in fr_section.items():
                        if isinstance(value, str) and "<<USER_STORIES_PLACEHOLDER>>" in value:
                             fr_section[key] = formatted_user_stories
              elif isinstance(fr_section, str) and "<<USER_STORIES_PLACEHOLDER>>" in fr_section:
                   srs_content["Functional Requirements"] = formatted_user_stories
         else:
              srs_content["Functional Requirements"] = {"Epic, User Stories and Acceptance Criteria": formatted_user_stories}

    Documentation.query.filter_by(ProjectID=project_id, DocumentType="SRS").delete()
    new_srs_document = Documentation(
         ProjectID=project_id,
         DocumentType="SRS",
         ProjectName=project.ProjectName,
         DocumentTitle=f"SRS for {project.ProjectName}",
         DocumentContent=json.dumps(srs_content),
         CreatedDate=datetime.now(),
         LastModifiedDate=datetime.now()
    )
    db.session.add(new_srs_document)
    db.session.commit()

    return jsonify({
         "message": "All content (user stories, diagrams, SRS) generated and saved successfully",
         "srs": srs_content
    }), 200

@content_blueprint.route('/get-user-story/<int:project_id>', methods=['GET'])
def get_user_stories(project_id: int):
    user_story_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="User Stories").first()
    if not user_story_doc:
        return jsonify({"error": "User stories not found for this project"}), 404
    try:
        user_stories = json.loads(user_story_doc.DocumentContent)
    except Exception as e:
        logger.error("Error parsing stored user stories: %s", e)
        return jsonify({"error": "Failed to parse stored user stories", "details": str(e)}), 500
    return jsonify({"data": user_stories}), 200

@content_blueprint.route('/documentation/SRS/<int:project_id>', methods=['GET'])
def download_srs_documentation(project_id: int):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    srs_doc = Documentation.query.filter_by(ProjectID=project_id, DocumentType="SRS").first()
    if not srs_doc:
        return jsonify({"error": "SRS content not found for this project"}), 404

    try:
        srs_json = json.loads(srs_doc.DocumentContent)
    except Exception as e:
        logger.error("Error parsing stored SRS content: %s", e)
        return jsonify({"error": "Failed to parse stored SRS content", "details": str(e)}), 500

    # Convert the SRS JSON to Markdown.
    markdown_content = convert_srs_json_to_markdown(srs_json)
    # Post-process the Functional Requirements section.
    markdown_content = post_process_functional_requirements(markdown_content)

    diagrams = []
    for record in SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).all():
        diagrams.append({
            "DiagramType": record.DiagramType,
            "DiagramData": record.DiagramData
        })

    output_dir = os.path.join(os.getcwd(), "temp")
    os.makedirs(output_dir, exist_ok=True)
    file_name = f"SRS_{project.ProjectName}_{project.ProjectID}.docx"
    file_path = os.path.join(output_dir, file_name)

    try:
        # print("start creating Word file")
        create_word_file(
            file_path=file_path,
            title=f"SRS for {project.ProjectName}",
            content=markdown_content,
            project_title=project.ProjectName,
            diagrams=diagrams,
            project_id=project.ProjectID
        )
    except Exception as e:
        logger.error("Error creating Word document: %s", e)
        return jsonify({"error": "Failed to create Word document", "details": str(e)}), 500

    static_dir = os.path.join(os.getcwd(), "static")
    os.makedirs(static_dir, exist_ok=True)
    static_file_path = os.path.join(static_dir, file_name)
    try:
        shutil.copy(file_path, static_file_path)
    except Exception as e:
        logger.error("Error copying file to static directory: %s", e)
        return jsonify({"error": "Failed to copy file to static directory", "details": str(e)}), 500

    download_link = url_for('static', filename=file_name, _external=True)
    return jsonify({"download_link": download_link}), 200