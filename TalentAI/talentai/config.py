"""Application configuration for TalentAI."""

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    """Default configuration with environment variable overrides."""

    SECRET_KEY = os.environ.get("TALENTAI_SECRET_KEY", "dev-talentai-change-in-production")
    DATABASE_PATH = os.environ.get(
        "TALENTAI_DB_PATH", str(BASE_DIR / "instance" / "talentai.db")
    )
    UPLOAD_FOLDER = os.environ.get(
        "TALENTAI_UPLOAD_FOLDER", str(BASE_DIR / "instance" / "uploads")
    )
    MAX_CONTENT_LENGTH = int(os.environ.get("TALENTAI_MAX_CONTENT_LENGTH", 10 * 1024 * 1024))
    ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}
    SEED_DEMO_USERS = os.environ.get("TALENTAI_SEED_DEMO_USERS", "1") == "1"


class TestConfig(Config):
    """Configuration used during automated testing."""

    TESTING = True
    SECRET_KEY = "test-secret-key"
    SEED_DEMO_USERS = False
