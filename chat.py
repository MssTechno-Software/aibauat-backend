import json
import sys
from flask import Blueprint, request, jsonify
from services_v2 import openai_response  # Assumes this function is available for LLM calls
from models import db, Conversation, Project

# Define a Flask blueprint for chat endpoints.
chat_blueprint = Blueprint('chat', __name__)

# Dictionary to store chat sessions per project id.
chat_sessions = {}

# Load the list of 30 questions (including sub-questions) globally.
with open('files/questions_converted.json', 'r') as f:
    questions_data = json.load(f)['questions']


class ChatSession:
    def __init__(self):
        self.history = []  # List of conversation messages (each with "role" and "message")
        self.mode = None   # "clarifying" or "sequential", decided after the first user input

        # Sequential mode state:
        self.current_main_index = 0
        self.current_question = None
        self.awaiting_followup = False
        self.followups = []
        self.answers = {}  # Mapping: question_id -> answer (from user)
        self.skipped_questions = set()  # Set to track skipped questions across phases

        # Clarifying mode state:
        self.asked_clarifications = set()
        self.skipped_clarifications = set()
        self.clarifying_closed = False
        # Internal clarifying phase tracker (managed in background)
        self.clarifying_phase = "primary"  # possible values: primary, secondary, user_story, context
        self.phase_counts = {
            "primary": 0,      # max 3 questions
            "secondary": 0,    # max 4 questions
            "user_story": 0,   # max 2 questions
            "context": 0       # max 2 questions
        }

    def start(self):
        """Begin the dialogue with the initial greeting."""
        greeting = "How can I help you?"
        self.history.append({"role": "AIBA", "message": greeting})
        return greeting

    def process_input(self, user_input):
        """
        Process the user's input and delegate processing based on the chosen mode.
        When the mode is not yet determined, use the first input to decide between
        clarifying (detailed input) and sequential (vague input) modes.
        """
        self.history.append({"role": "user", "message": user_input})
        if self.mode is None:
            self.mode = self.decide_mode(user_input)
            print("Debug:: mode decided", self.mode)

        if self.mode == "clarifying":
            return self.process_clarifying_input(user_input)
        elif self.mode == "sequential":
            return self.process_sequential_input(user_input)

    def decide_mode(self, user_input):
        """
        Use the LLM to decide if the user's initial input is detailed enough to warrant clarifying mode.
        Returns "clarifying" if the input is detailed, or "sequential" if it is vague/high-level.
        """
        prompt = f"""
        Please analyze the following user input and decide if it is thorough and detailed or vague and high-level.
        User Input: "{user_input}"
        If the input is thorough and detailed, answer with "clarifying".
        If the input is vague or high-level, answer with "sequential".
        Please output only one of the two words.
        """
        mode = openai_response(prompt).strip().lower()
        if mode not in ["clarifying", "sequential"]:
            mode = "sequential"
        return mode

    def get_chat_history_text(self):
        return "\n".join([f"{entry['role']}: {entry['message']}" for entry in self.history])

    def process_clarifying_input(self, user_input):
        # Update the conversation context from the complete history (Q&A).
        context = self.get_chat_history_text()
        print(f"Debug:: clarifying_phase: {self.clarifying_phase}")

        # Build a phase-specific prompt based on the current clarifying phase.
        max_questions = 0
        if self.clarifying_phase == "primary":
            max_questions = 3
            phase_prompt = (
                f"Assess whether details have been collected on the primary topics: *User Roles & Permissions*, Key Functionalities "
                f"& System Behaviors, *core integrations*, and project scope. Provide one clarifying question. "
                f"If sufficient details exist, output 'No further questions.'"
                f" **Return string in a strict format: only a clear, concise question**"
            )
        elif self.clarifying_phase == "secondary":
            max_questions = 4
            phase_prompt = (
                f"Based on context check whether details have been collected on secondary topics: *Company/Website Details*, *Project Budget*, "
                f"*Target Audience*, Potential Risks, and Post-Launch Support if not dont forget to ask. Provide one clarifying question. "
                f"If sufficient details exist, output 'No further questions.'"
                f" **Return string in a strict format: only a clear, concise question**"
            )
        elif self.clarifying_phase == "user_story":
            max_questions = 2
            phase_prompt = (
                f"Based on the conversation context, determine if more details are needed to derive epics, "
                f"user stories, and acceptance criteria. Provide one clarifying question focusing on this area. "
                f"If details are sufficient, output 'No further questions.'"
                f" **Return string in a strict format: only a clear, concise question**"
            )
        elif self.clarifying_phase == "context":
            max_questions = 2
            phase_prompt = (
                f"Assess the conversation context below to determine if any further clarifications are needed "
                f"to fully understand the project context. Provide one clarifying question. "
                f"If sufficient details are provided, output 'No further questions'"
                f" **Return string in a strict format: only a clear, concise question.**"
            )

        # Add skipped questions/topics in the prompt
        skipped_questions_text = "\n".join([f"- {q}" for q in self.skipped_questions])
        skip_prompt = f"\nThe following topics/questions have already been skipped and should not be asked again:\n{skipped_questions_text}\n"

        # Prepare the final prompt to send to the LLM
        full_prompt = f"Conversation Context:\n{context}\n{skip_prompt}{phase_prompt}"

        # Check if the maximum number of questions for the current phase has already been asked.
        if self.phase_counts[self.clarifying_phase] >= max_questions:
            # Transition to the next phase in the new order
            if self.clarifying_phase == "primary":
                self.clarifying_phase = "secondary"
                self.phase_counts["secondary"] = 0
            elif self.clarifying_phase == "secondary":
                self.clarifying_phase = "user_story"
                self.phase_counts["user_story"] = 0
            elif self.clarifying_phase == "user_story":
                self.clarifying_phase = "context"
                self.phase_counts["context"] = 0
            else:
                self.clarifying_closed = True
                closing_response = "Thank you for the details. All necessary clarifications have been collected."
                self.history.append({"role": "AIBA", "message": closing_response})
                return closing_response
            # Recursively call the function with the updated phase without making an API call.
            return self.process_clarifying_input(user_input)

        # Increment the phase count before calling the API (to ensure we don't exceed the limit).
        self.phase_counts[self.clarifying_phase] += 1

        # Call the OpenAI API to get the clarifying question.
        llm_response = openai_response(full_prompt).strip()
        print("Debug:: llm_response::",llm_response)

        # If the question was skipped, add it to skipped questions
        if "skip" in llm_response.lower():
            self.skipped_questions.add(llm_response)

        # Check if the LLM indicates no further questions are needed in this phase.
        if llm_response.lower() in [
            "no further questions.",
            "no further clarifications.",
            "no further follow-up needed."
        ]:
            if self.clarifying_phase == "primary":
                self.clarifying_phase = "secondary"
            elif self.clarifying_phase == "secondary":
                self.clarifying_phase = "user_story"
            elif self.clarifying_phase == "user_story":
                self.clarifying_phase = "context"
            else:
                self.clarifying_closed = True
                closing_response = "Thank you for the details. All necessary clarifications have been collected."
                self.history.append({"role": "AIBA", "message": closing_response})
                return closing_response

            # After changing phase, generate the next clarifying question.
            return self.process_clarifying_input(user_input)

        # Use the LLM's output directly as the clarifying question.
        clarifying_question = llm_response

        # Append the selected clarifying question to the conversation history.
        self.history.append({"role": "AIBA", "message": clarifying_question})

        # Return the dynamically generated clarifying question.
        return clarifying_question

    def process_sequential_input(self, user_input):
        if self.awaiting_followup:
            self.store_answer(self.current_question, user_input)
            if self.followups:
                followup = self.followups.pop(0)
                self.history.append({"role": "AIBA", "message": followup})
                return followup
            else:
                self.awaiting_followup = False
                return self.ask_next_main_question()
        else:
            if user_input.strip().lower() == "skip":
                if self.current_question:
                    self.skipped_questions.add(self.current_question.get('id'))
                return self.ask_next_main_question()
            else:
                if self.current_question:
                    self.store_answer(self.current_question, user_input)
                    self.followups = self.generate_followups(self.current_question, user_input)
                    if self.followups:
                        self.awaiting_followup = True
                        followup = self.followups.pop(0)
                        self.history.append({"role": "AIBA", "message": followup})
                        return followup
                return self.ask_next_main_question()

    def ask_next_main_question(self):
        while self.current_main_index < len(questions_data):
            question_obj = questions_data[self.current_main_index]
            self.current_main_index += 1
            if question_obj['id'] in self.answers or question_obj['id'] in self.skipped_questions:
                continue
            self.current_question = question_obj
            self.history.append({"role": "AIBA", "message": question_obj['text']})
            return question_obj['text']
        return "Thank you for answering all the questions."


    def store_answer(self, question_obj, answer):
        self.answers[question_obj['id']] = answer

    def generate_followups(self, question_obj, answer):
        context = self.get_chat_history_text()
        prompt = f"""
        You are an experienced Business Analyst tasked with gathering comprehensive details for a project documentation system.

        Your primary objective is to capture in-depth information to support the creation of:
        - Epics (high-level business goals),
        - User Requirements (detailed user needs),
        - Acceptance Criteria (conditions for completion).

        Focus on:
        - User Roles & Permissions,
        - Key Functionalities & System Behaviors,
        - Core Integrations and Data Sources,
        - Project Scope (what is in-scope vs. out-of-scope).

        If primary topics are covered or explicitly skipped, consider secondary details:
        - Company/Website Details,
        - Project Budget and Financial Constraints,
        - Target Audience and Stakeholder Demographics,
        - Potential Risks and Challenges,
        - Post-Launch Support Details.

        Conversation Context:
        {context}

        Guidelines:
        - Do not ask about topics that have been explicitly skipped.
        - Do not repeat previously asked clarifying questions.
        - Ask only one focused clarifying question at a time.
        If all necessary details are covered, output "No further questions.".
        """
        response = openai_response(prompt).strip()
        if response.lower() in ["no further questions.", "no further follow-up needed."]:
            return []
        try:
            followups = json.loads(response)
            if isinstance(followups, list):
                return followups
            else:
                return []
        except json.JSONDecodeError:
            return []


# This endpoint is registered by Connexion from openapi.yaml.
def start_chat(project_id):
    project = Project.query.get(project_id)
    if project is None:
        return jsonify({"error": "Project not found"}), 404

    session = ChatSession()
    chat_sessions[project_id] = session
    greeting = session.start()
    update_conversation_db(project_id, session.history)
    return jsonify({"response": greeting})


# This endpoint is registered by Connexion from openapi.yaml.
def chat_message(project_id):
    data = request.get_json(silent=True) or {}
    user_message = data.get("user_message") or data.get("User_message")
    if not user_message:
        return jsonify({"response": "Please provide a valid message."}), 400
    session = chat_sessions.get(project_id)
    if session is None:
        return jsonify({"response": "No active chat session for this project. Please start a session first."}), 400
    response = session.process_input(user_message)
    update_conversation_db(project_id, session.history)
    return jsonify({"response": response})

@chat_blueprint.route('/conversation/<int:project_id>', methods=['GET'])
def get_conversation(project_id):
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if conversation:
        return jsonify({"conversation": conversation.conversation_data.get("conversation", [])}), 200
    else:
        return jsonify({"conversation": []}), 200

# @chat_blueprint.route('/conversation/<int:project_id>', methods=['POST'])
# def manual_save_conversation(project_id):
#     data = request.get_json()
#     if not data or 'conversation' not in data:
#         return jsonify({"error": "Missing conversation data"}), 400

#     conversation_payload = data['conversation']
#     # Check if the payload is already in Q&A format.
#     if conversation_payload and isinstance(conversation_payload, list) and "Q" in conversation_payload[0]:
#         qa_data = conversation_payload
#     else:
#         qa_data = transform_history_to_qa(conversation_payload)

#     project = Project.query.get(project_id)
#     if not project:
#         return jsonify({"error": "Project not found"}), 404

#     conversation = Conversation.query.filter_by(project_id=project_id).first()
#     if conversation:
#         conversation.conversation_data = {"conversation": qa_data}
#     else:
#         #conversation = Conversation(project_id=project, conversation_data={"conversation": qa_data})
#         conversation = Conversation(project_id=project_id, conversation_data={"conversation": qa_data})
#         db.session.add(conversation)
#     db.session.commit()
#     return jsonify({"message": "Conversation saved successfully", "project_id": project_id}), 200

@chat_blueprint.route('/conversation/<int:project_id>', methods=['POST'])
def manual_save_conversation(project_id):
    data = request.get_json()
    if not data or 'conversation' not in data:
        return jsonify({"error": "Missing conversation data"}), 400

    conversation_payload = data['conversation']
    # Check if the payload is already in Q&A format.
    if conversation_payload and isinstance(conversation_payload, list) and "Q" in conversation_payload[0]:
        qa_data = conversation_payload
    else:
        qa_data = transform_history_to_qa(conversation_payload)

    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if conversation:
        conversation.conversation_data = {"conversation": qa_data}
    else:
        conversation = Conversation(project_id=project_id, conversation_data={"conversation": qa_data})
        db.session.add(conversation)
    db.session.commit()
    return jsonify({"message": "Conversation saved successfully", "project_id": project_id}), 200

def transform_history_to_qa(history):
    """
    Transform the conversation history into a list of Q&A pairs.
    Each pair is a dict with keys "Q" and "A". If a question is not answered, the answer is empty.
    """
    qa_list = []
    current_q = None
    for entry in history:
        if entry.get("role") == "AIBA":
            if current_q is not None:
                qa_list.append({"Q": current_q, "A": ""})
            current_q = entry.get("message", "")
        elif entry.get("role") == "user":
            if current_q is not None:
                qa_list.append({"Q": current_q, "A": entry.get("message", "")})
                current_q = None
    if current_q is not None:
        qa_list.append({"Q": current_q, "A": ""})
    return qa_list


def update_conversation_db(project_id, history):
    """
    Transform the conversation history to Q&A pairs and save it to the database.
    """
    qa_data = transform_history_to_qa(history)
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if conversation:
        conversation.conversation_data = {"conversation": qa_data}
    else:
        conversation = Conversation(project_id=project_id, conversation_data={"conversation": qa_data})
        db.session.add(conversation)
    db.session.commit()




if __name__ == '__main__':
    session = ChatSession()
    print("Debug:: AIBA:", session.start())
    while True:
        user_input = input("User: ")
        print("Debug:: user_input",user_input)
        if user_input.lower() in ["quit", "exit"]:
            break
        # Reset clarifying_closed to False for every new input
        session.clarifying_closed = False
        response = session.process_input(user_input)
        print("Debug:: AIBA:", response)
