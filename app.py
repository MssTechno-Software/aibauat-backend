# app.py (snippet)
from flask import request, jsonify
from datetime import datetime
from models import db, Project, Documentation, SystemArchitectureDiagram, Conversation, ProjectSession
import os

def reset_project_session(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    # Try to get the existing session
    session = project.session
    if not session:
        # Option 1: Create a new session if one doesn't exist.
        from models import ProjectSession
        session = ProjectSession(project_id=project.ProjectID)
        db.session.add(session)
        db.session.commit()
        # Now you have a session to reset.

    # Reset session fields
    session.responses = {}
    session.skipped_questions = []
    session.current_index = 0
    session.follow_up_attempts = {}
    session.active_follow_ups = []
    session.current_main_question = None
    session.complete_context = ""
    session.asked_followups = []

    # Reset conversation data.
    conversation = Conversation.query.filter_by(project_id=project_id).first()
    if conversation:
        conversation.conversation_data = {}

    db.session.commit()
    return jsonify({"message": "Session reset successfully", "project_id": project_id})


def create_project():
    data = request.json
    # Validate required fields
    required_fields = ['ProjectName', 'CreatedBy', 'ClientName', 'ProjectManager', 'ProductOwner', 'BusinessAnalysts']
    for field in required_fields:
        if not data.get(field):
            return jsonify({"error": f"{field} field is required"}), 400

    # Check for duplicate project name
    project_name = data.get('ProjectName')
    existing_project = Project.query.filter_by(ProjectName=project_name).first()
    if existing_project:
        return jsonify({"error": f"Project with name '{project_name}' already exists"}), 400

    # Convert date strings if provided
    start_date = data.get('StartDate')
    end_date = data.get('EndDate')
    try:
        if start_date:
            start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
        if end_date:
            end_date = datetime.strptime(end_date, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD"}), 400

    # Create and save the new project
    project = Project(
        ProjectName = project_name,
        CreatedBy = data.get('CreatedBy'),
        ClientName = data.get('ClientName'),
        ProjectManager = data.get('ProjectManager'),
        ProductOwner = data.get('ProductOwner'),
        BusinessAnalysts = data.get('BusinessAnalysts'),
        StartDate = start_date,
        EndDate = end_date,
        Status = data.get('Status')
    )
    db.session.add(project)
    db.session.commit()

    return jsonify({"message": "Project created successfully", "ProjectID": project.ProjectID}), 201


def get_all_projects():
    projects = Project.query.all()
    if not projects:
        return jsonify({"message": "No projects found"}), 404

    projects_data = []
    for project in projects:
        projects_data.append({
            "ProjectID": project.ProjectID,
            "ProjectName": project.ProjectName,
            "StartDate": project.StartDate.strftime('%Y-%m-%d') if project.StartDate else None,
            "EndDate": project.EndDate.strftime('%Y-%m-%d') if project.EndDate else None,
            "Status": project.Status,
            "CreatedBy": project.CreatedBy,
            "ClientName": project.ClientName,
            "ProjectManager": project.ProjectManager,
            "ProductOwner": project.ProductOwner,
            "BusinessAnalysts": project.BusinessAnalysts
        })
    return jsonify({"projects": projects_data}), 200


def get_project(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    project_data = {
        "ProjectID": project.ProjectID,
        "ProjectName": project.ProjectName,
        "StartDate": project.StartDate.strftime('%Y-%m-%d') if project.StartDate else None,
        "EndDate": project.EndDate.strftime('%Y-%m-%d') if project.EndDate else None,
        "Status": project.Status,
        "CreatedBy": project.CreatedBy,
        "ClientName": project.ClientName,
        "ProjectManager": project.ProjectManager,
        "ProductOwner": project.ProductOwner,
        "BusinessAnalysts": project.BusinessAnalysts
    }
    return jsonify(project_data), 200


def delete_project(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    # Delete related documentation and diagrams
    Documentation.query.filter_by(ProjectID=project_id).delete()
    SystemArchitectureDiagram.query.filter_by(ProjectID=project_id).delete()

    # Delete all conversations related to the project
    Conversation.query.filter_by(project_id=project_id).delete(synchronize_session=False)

    # Delete the project session if it exists
    if project.session:
        db.session.delete(project.session)

    # Delete the project record
    db.session.delete(project)
    db.session.commit()

    return jsonify({"message": "Project successfully deleted"}), 200


def update_project(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({"error": "Project not found"}), 404

    data = request.json
    if not data:
        return jsonify({"error": "No data provided"}), 400

    # Ensure required fields are not empty if provided
    for field in ['ProjectName', 'CreatedBy', 'ClientName', 'ProjectManager', 'ProductOwner', 'BusinessAnalysts']:
        if field in data and not data[field]:
            return jsonify({"error": f"{field} cannot be empty"}), 400

    # Check for duplicate project name if changed
    if 'ProjectName' in data and data['ProjectName'] != project.ProjectName:
        existing_project = Project.query.filter_by(ProjectName=data['ProjectName']).first()
        if existing_project:
            return jsonify({"error": "A project with this name already exists."}), 400

    # Convert date fields if provided
    try:
        if 'StartDate' in data and data['StartDate']:
            project.StartDate = datetime.strptime(data['StartDate'], '%Y-%m-%d').date()
        if 'EndDate' in data and data['EndDate']:
            project.EndDate = datetime.strptime(data['EndDate'], '%Y-%m-%d').date()
    except ValueError:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD"}), 400

    # Update project details
    project.ProjectName = data.get('ProjectName', project.ProjectName)
    project.Status = data.get('Status', project.Status)
    project.CreatedBy = data.get('CreatedBy', project.CreatedBy)
    project.ClientName = data.get('ClientName', project.ClientName)
    project.ProjectManager = data.get('ProjectManager', project.ProjectManager)
    project.ProductOwner = data.get('ProductOwner', project.ProductOwner)
    project.BusinessAnalysts = data.get('BusinessAnalysts', project.BusinessAnalysts)

    db.session.commit()
    return jsonify({"message": "Project updated successfully"}), 200

def upload_images(project_id):
    project = Project.query.get(project_id)
    if not project:
        return jsonify({'error': 'Project not found'}), 404

    base_upload_dir = 'uploads'
    # Create the base upload directory if it doesn't exist
    if not os.path.exists(base_upload_dir):
        os.makedirs(base_upload_dir, exist_ok=True)

    # Create a project-specific subdirectory
    project_upload_dir = os.path.join(base_upload_dir, str(project_id))
    if not os.path.exists(project_upload_dir):
        os.makedirs(project_upload_dir, exist_ok=True)
    print(f"Upload folder for project created at: {os.path.join(os.getcwd(), project_upload_dir)}")

    print("Request received!")
    print("Request files:", request.files)

    if 'images' not in request.files:
        return jsonify({'success': False, 'message': 'No images uploaded'})

    files = request.files.getlist('images')
    print("Files received:", files)

    saved_files = []

    for file in files:
        print("Processing file:", file.filename)
        if file.filename == '':
            continue  # Skip empty files
        file_path = os.path.join(project_upload_dir, file.filename)
        file.save(file_path)
        saved_files.append(file.filename)

    if saved_files:
        return jsonify({'success': True, 'message': 'Images uploaded successfully!', 'uploaded_files': saved_files})
    else:
        return jsonify({'success': False, 'message': 'No valid images uploaded'})
