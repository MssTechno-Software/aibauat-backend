# #config.py
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

class Config:
    # SQLALCHEMY_DATABASE_URI = os.getenv('DATABASE_URL', 'sqlite:///project_v3.db')
    SQLALCHEMY_DATABASE_URI = os.getenv('DATABASE_URL', 'postgresql://postgres:Venkat45@localhost:5432/honda_db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = os.getenv('SECRET_KEY', os.urandom(24))
    TEMP_DIR = BASE_DIR / 'temp'
    UPLOAD_DIR = BASE_DIR / 'uploads'

# config.py
# import os
# from pathlib import Path

# BASE_DIR = Path(__file__).resolve().parent


# def _database_url():
#     url = os.getenv('DATABASE_URL', 'sqlite:///project_v3.db')
#     if url.startswith('postgres://'):
#         url = url.replace('postgres://', 'postgresql://', 1)
#     return url


# class Config:
#     SQLALCHEMY_DATABASE_URI = _database_url()
#     SQLALCHEMY_TRACK_MODIFICATIONS = False
#     SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 300}
#     SECRET_KEY = os.getenv('SECRET_KEY', os.urandom(24))
#     TEMP_DIR = BASE_DIR / 'temp'
#     UPLOAD_DIR = BASE_DIR / 'uploads'