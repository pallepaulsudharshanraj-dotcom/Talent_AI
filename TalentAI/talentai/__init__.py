"""Flask application factory for TalentAI."""

from pathlib import Path
from typing import Optional, Type

from flask import Flask, jsonify, render_template, request

from talentai.auth import auth_bp, load_logged_in_user
from talentai.config import Config
from talentai.db import close_db, init_db
from talentai.routes import main_bp


def create_app(config_class: Optional[Type[Config]] = None, config_overrides: Optional[dict] = None) -> Flask:
    """Create and configure the TalentAI Flask application."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class or Config)
    if config_overrides:
        app.config.update(config_overrides)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["DATABASE_PATH"]).parent.mkdir(parents=True, exist_ok=True)

    init_db(app.config["DATABASE_PATH"], seed_demo=app.config.get("SEED_DEMO_USERS", True))

    app.teardown_appcontext(close_db)
    app.before_request(load_logged_in_user)

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)

    @app.errorhandler(403)
    def forbidden(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Forbidden: insufficient permissions"}), 403
        return render_template("error.html", code=403, title="Access Denied", message="You do not have permission to view this resource."), 403

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found"}), 404
        return render_template("error.html", code=404, title="Not Found", message="The requested resource could not be found."), 404

    @app.errorhandler(413)
    def file_too_large(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Uploaded file exceeds 10 MB limit"}), 413
        return render_template("error.html", code=413, title="File Too Large", message="Uploaded resume exceeds the 10 MB maximum size."), 413

    return app
