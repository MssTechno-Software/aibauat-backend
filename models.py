#models.py
from flask_sqlalchemy import SQLAlchemy
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
db = SQLAlchemy()
import uuid

class Project(db.Model):
    __tablename__ = 'Project'
    ProjectID = db.Column(db.Integer, primary_key=True)
    ProjectName = db.Column(db.String(255), nullable=False)  # This is mandatory
    StartDate = db.Column(db.Date, nullable=True)           # Optional
    EndDate = db.Column(db.Date, nullable=True)             # Optional
    Status = db.Column(db.String(50), nullable=True)        # Optional
    CreatedBy = db.Column(db.String(255), nullable=False)  # This is mandatory
    ClientName = db.Column(db.String(255), nullable=False)
    ProjectManager = db.Column(db.String(255), nullable=False)
    ProductOwner = db.Column(db.String(255), nullable=False)
    BusinessAnalysts = db.Column(db.String(255), nullable=False)
    
    requirements = db.relationship('Requirement', backref='project', lazy=True)
    epics = db.relationship('Epic', backref='project', lazy=True)
    wbs = db.relationship('WBS', backref='project', lazy=True)
    system_architecture_diagrams = db.relationship('SystemArchitectureDiagram', backref='project', lazy=True)
    documentation = db.relationship('Documentation', backref='project', lazy=True)
    estimates = db.relationship('Estimate', backref='project', lazy=True)


class Conversation(db.Model):
    __tablename__ = 'Conversation'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    conversation_data = db.Column(db.JSON, nullable=False)  # Store Q&A as JSON
    # timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    project = db.relationship('Project', backref=db.backref('conversations', lazy=True))


class ProjectSession(db.Model):
    __tablename__ = 'ProjectSession'
    project_id = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), primary_key=True)
    responses = db.Column(db.JSON, default=dict)
    skipped_questions = db.Column(db.JSON, default=list)
    current_index = db.Column(db.Integer, default=0)
    follow_up_attempts = db.Column(db.JSON, default=dict)
    active_follow_ups = db.Column(db.JSON, default=list)
    current_main_question = db.Column(db.String)
    complete_context = db.Column(db.Text, default="")
    asked_followups = db.Column(db.JSON, default=list)

    # Establish a relationship with the Project table
    project = db.relationship('Project', backref=db.backref('session', uselist=False))


class Question(db.Model):
    __tablename__ = 'Question'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    text = db.Column(db.String, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('Question.id'), nullable=True)  # Follow-ups

class Response(db.Model):
    __tablename__ = 'Response'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('Question.id'), nullable=False)
    answer = db.Column(db.String, nullable=True)
    skipped = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())


class Requirement(db.Model):
    __tablename__ = 'Requirement'
    RequirementID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    RequirementType = db.Column(db.String(100))
    RequirementDescription = db.Column(db.Text)
    Priority = db.Column(db.String(50))
    Status = db.Column(db.String(50))

class Epic(db.Model):
    __tablename__ = 'Epic'
    EpicID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    EpicName = db.Column(db.String(255))
    EpicDescription = db.Column(db.Text)
    Priority = db.Column(db.String(50))
    Status = db.Column(db.String(50))
    EstimatedEffort = db.Column(db.Float)

    user_stories = db.relationship('UserStory', backref='epic', lazy=True)

class UserStory(db.Model):
    __tablename__ = 'UserStory'
    UserStoryID = db.Column(db.Integer, primary_key=True)
    EpicID = db.Column(db.Integer, db.ForeignKey('Epic.EpicID'), nullable=False)
    UserStoryTitle = db.Column(db.String(255))
    UserStoryDescription = db.Column(db.Text)
    AcceptanceCriteria = db.Column(db.Text)
    Priority = db.Column(db.String(50))
    Status = db.Column(db.String(50))
    EstimatedEffort = db.Column(db.Float)

class WBS(db.Model):
    __tablename__ = 'WBS'
    WBSID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    WBSName = db.Column(db.String(255))
    WBSElementDescription = db.Column(db.Text)
    ParentElementID = db.Column(db.Integer, db.ForeignKey('WBS.WBSID'))
    EstimatedEffort = db.Column(db.Float)
    Status = db.Column(db.String(50))

    parent_element = db.relationship('WBS', remote_side=[WBSID])

class SystemArchitectureDiagram(db.Model):
    __tablename__ = 'SystemArchitectureDiagram'
    DiagramID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    DiagramName = db.Column(db.String(255))
    DiagramType = db.Column(db.String(100))
    #DiagramData = db.Column(db.String(1000))
    DiagramData = db.Column(db.Text) 
    CreatedDate = db.Column(db.Date)

class Documentation(db.Model):
    __tablename__ = 'Documentation'
    DocumentationID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    ProjectName = db.Column(db.String(255))
    DocumentType = db.Column(db.String(100))
    DocumentTitle = db.Column(db.String(255))
    DocumentContent = db.Column(db.Text)
    CreatedDate = db.Column(db.Date)
    LastModifiedDate = db.Column(db.Date)

class Estimate(db.Model):
    __tablename__ = 'Estimate'
    EstimateID = db.Column(db.Integer, primary_key=True)
    ProjectID = db.Column(db.Integer, db.ForeignKey('Project.ProjectID'), nullable=False)
    EstimateType = db.Column(db.String(100))
    EstimateValue = db.Column(db.Float)
    EstimationMethod = db.Column(db.String(100))
    CreatedDate = db.Column(db.Date)