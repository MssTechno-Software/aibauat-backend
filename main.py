#main.py
import connexion
from flask_cors import CORS
from models import db
from config import Config
from chat import chat_blueprint  # Import the blueprint
from content import content_blueprint
from documents import documents_blueprint
# Create a Connexion application
app = connexion.App(__name__, specification_dir='./')
flask_app = app.app

# Configure your Flask app
flask_app.config.from_object(Config)

# keep JSON key order exactly as stored (Flask sorts keys alphabetically by default,
# which scrambles BRD/SRD sections, table columns and item fields)
flask_app.json.sort_keys = False

# # Enable CORS for all routes
# CORS(flask_app, resources={
#     r"/*": {
#         "origins": ["http://localhost:5173", "http://aiba-dev-frontend.247demo.ca","*"],
#         "methods": ["GET", "POST", "PUT", "DELETE"],
#         "allow_headers": ["Content-Type", "Authorization"]
#     }
# })

CORS(flask_app)

# Register the blueprints
flask_app.register_blueprint(chat_blueprint)
flask_app.register_blueprint(content_blueprint)
flask_app.register_blueprint(documents_blueprint)
# Initialize the database
db.init_app(flask_app)
with flask_app.app_context():
    db.create_all()

# Add the API using the OpenAPI spec file
app.add_api('openapi.yaml')

if __name__ == '__main__':
    app.run(port=5000)