"""Authentication and role-based access control (RBAC) for TalentAI."""

from functools import wraps
from typing import Callable

from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from talentai.db import (
    create_user,
    get_db,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
    log_activity,
)


auth_bp = Blueprint("auth", __name__)


def load_logged_in_user() -> None:
    """Populate flask.g.user from the active session cookie."""
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
    else:
        g.user = get_user_by_id(get_db(), int(user_id))
        if g.user is None:
            session.clear()


def login_required(view: Callable) -> Callable:
    """Require an authenticated user for HTML or JSON API endpoints."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view: Callable) -> Callable:
    """Require an authenticated HR Admin user (`role == 'admin'`)."""

    @wraps(view)
    @login_required
    def wrapped_view(*args, **kwargs):
        if g.user.get("role") != "admin":
            if request.path.startswith("/api/"):
                return jsonify({"error": "HR Admin privileges required"}), 403
            return render_template(
                "error.html",
                code=403,
                title="HR Admin Access Required",
                message="Only HR Admin accounts can access the full candidate pipeline and CSV export.",
            ), 403
        return view(*args, **kwargs)

    return wrapped_view


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and create a session."""
    if g.user is not None:
        return redirect(url_for("main.admin_dashboard" if g.user["role"] == "admin" else "main.dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        db = get_db()
        user = get_user_by_email(db, email)

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "danger")
            return render_template("login.html"), 401

        session.clear()
        session["user_id"] = user["id"]
        log_activity(db, user_id=user["id"], action="USER_LOGIN", resource_type="user", resource_id=user["id"], details=f"Role={user['role']}")

        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect(url_for("main.admin_dashboard" if user["role"] == "admin" else "main.dashboard"))

    return render_template("login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new standard user account (always assigned role='user')."""
    if g.user is not None:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not username or not email or len(password) < 6:
            flash("Provide a username, valid email, and password (minimum 6 characters).", "danger")
            return render_template("register.html"), 400

        db = get_db()
        if get_user_by_email(db, email) or get_user_by_username(db, username):
            flash("An account with that username or email already exists.", "danger")
            return render_template("register.html"), 409

        user_id = create_user(db, username=username, email=email, password=password, role="user")
        log_activity(db, user_id=user_id, action="USER_REGISTERED", resource_type="user", resource_id=user_id, details=email)
        flash("Account created successfully. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Clear the active session."""
    db = get_db()
    log_activity(db, user_id=g.user["id"], action="USER_LOGOUT", resource_type="user", resource_id=g.user["id"])
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))
