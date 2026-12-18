"""Core application routes for resume upload, RBAC dashboards, CSV export, and JSON API."""

import csv
import io
from pathlib import Path
import uuid

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from werkzeug.utils import secure_filename

from talentai.auth import admin_required, login_required
from talentai.db import (
    delete_resume_by_id,
    get_all_resumes,
    get_db,
    get_pipeline_events_for_resume,
    get_recent_activity_logs,
    get_recent_pipeline_events,
    get_resume_by_id,
    get_resumes_for_user,
    log_activity,
)
from talentai.pipeline.extractor import ExtractionError
from talentai.pipeline.nlp_parser import SKILL_VOCABULARY
from talentai.pipeline.orchestrator import TalentPipelineOrchestrator


main_bp = Blueprint("main", __name__)


def _allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _can_access_resume(user: dict, resume: dict) -> bool:
    return user["role"] == "admin" or resume["user_id"] == user["id"]


def _save_and_process_upload(file_storage) -> tuple[dict, int]:
    """Validate uploaded file, store safely, and trigger the event-driven pipeline."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Please select a resume file (.pdf, .docx, or .txt).")

    safe_original = secure_filename(file_storage.filename)
    if not safe_original or not _allowed_file(safe_original):
        raise ValueError("Unsupported file type. Allowed formats: PDF, DOCX, TXT.")

    stored_name = f"{uuid.uuid4().hex}_{safe_original}"
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest_path = upload_dir / stored_name
    file_storage.save(str(dest_path))

    db = get_db()
    orchestrator = TalentPipelineOrchestrator(db)
    try:
        result = orchestrator.process_resume(
            user_id=g.user["id"],
            original_filename=safe_original,
            stored_filename=stored_name,
            file_path=dest_path,
        )
    except ExtractionError as exc:
        dest_path.unlink(missing_ok=True)
        raise ValueError(str(exc)) from exc

    resume = get_resume_by_id(db, result.resume_id)
    return resume, 201


@main_bp.route("/")
def index():
    """Redirect authenticated users to their role-appropriate dashboard."""
    if g.user is None:
        return redirect(url_for("auth.login"))
    if g.user["role"] == "admin":
        return redirect(url_for("main.admin_dashboard"))
    return redirect(url_for("main.dashboard"))


@main_bp.route("/dashboard")
@login_required
def dashboard():
    """Standard user dashboard showing only the current user's uploaded resumes."""
    db = get_db()
    resumes = get_resumes_for_user(db, g.user["id"])
    avg_score = round(sum(r["overall_score"] for r in resumes) / len(resumes), 1) if resumes else 0.0
    return render_template(
        "dashboard.html",
        resumes=resumes,
        avg_score=avg_score,
        skill_vocab=list(SKILL_VOCABULARY.keys()),
    )


@main_bp.route("/upload", methods=["POST"])
@login_required
def upload_resume():
    """Handle resume upload from the web UI and trigger the event-driven pipeline."""
    file_storage = request.files.get("resume")
    try:
        resume, _status = _save_and_process_upload(file_storage)
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("main.dashboard"))

    flash(
        f"Processed '{resume['original_filename']}' for {resume['candidate_name']} "
        f"(Overall Score: {resume['overall_score']}/100 in {resume['processing_ms']} ms).",
        "success",
    )
    return redirect(url_for("main.resume_detail", resume_id=resume["id"]))


@main_bp.route("/resumes/<int:resume_id>")
@login_required
def resume_detail(resume_id: int):
    """Display candidate profile, 24-skill matches, 4-dimension scores, and pipeline events."""
    db = get_db()
    resume = get_resume_by_id(db, resume_id)
    if resume is None:
        abort(404)
    if not _can_access_resume(g.user, resume):
        abort(403)

    events = get_pipeline_events_for_resume(db, resume_id)
    return render_template(
        "resume_detail.html",
        resume=resume,
        events=events,
        skill_vocab=list(SKILL_VOCABULARY.keys()),
    )


@main_bp.route("/resumes/<int:resume_id>/delete", methods=["POST"])
@login_required
def delete_resume(resume_id: int):
    """Delete a resume record and uploaded file (owner or HR Admin only)."""
    db = get_db()
    resume = get_resume_by_id(db, resume_id)
    if resume is None:
        abort(404)
    if not _can_access_resume(g.user, resume):
        abort(403)

    stored_path = Path(current_app.config["UPLOAD_FOLDER"]) / resume["stored_filename"]
    stored_path.unlink(missing_ok=True)
    delete_resume_by_id(db, resume_id)
    log_activity(
        db,
        user_id=g.user["id"],
        action="RESUME_DELETED",
        resource_type="resume",
        resource_id=resume_id,
        details=f"Deleted {resume['original_filename']}",
    )
    flash(f"Deleted resume '{resume['original_filename']}'.", "info")
    if g.user["role"] == "admin" and request.form.get("next") == "admin":
        return redirect(url_for("main.admin_dashboard"))
    return redirect(url_for("main.dashboard"))


@main_bp.route("/admin")
@admin_required
def admin_dashboard():
    """HR Admin pipeline dashboard with filtering, sorting, KPIs, and activity logs."""
    search = request.args.get("q", "")
    skill = request.args.get("skill", "")
    sort_by = request.args.get("sort", "created_at")
    min_score_raw = request.args.get("min_score", "").strip()
    min_score = None
    if min_score_raw:
        try:
            min_score = float(min_score_raw)
        except ValueError:
            min_score = None

    db = get_db()
    resumes = get_all_resumes(db, search=search, skill=skill, min_score=min_score, sort_by=sort_by)
    all_unfiltered = get_all_resumes(db)
    recent_events = get_recent_pipeline_events(db, limit=20)
    activity_logs = get_recent_activity_logs(db, limit=20)

    total_count = len(all_unfiltered)
    avg_overall = round(sum(r["overall_score"] for r in all_unfiltered) / total_count, 1) if total_count else 0.0
    avg_ms = round(sum(r["processing_ms"] for r in all_unfiltered) / total_count, 1) if total_count else 0.0
    high_potential = sum(1 for r in all_unfiltered if r["overall_score"] >= 75.0)

    return render_template(
        "admin.html",
        resumes=resumes,
        total_count=total_count,
        avg_overall=avg_overall,
        avg_ms=avg_ms,
        high_potential=high_potential,
        recent_events=recent_events,
        activity_logs=activity_logs,
        skill_vocab=list(SKILL_VOCABULARY.keys()),
        filters={"q": search, "skill": skill, "min_score": min_score_raw, "sort": sort_by},
    )


@main_bp.route("/admin/export.csv")
@admin_required
def export_csv():
    """Export candidate records and scores as a downloadable CSV report (HR Admin only)."""
    search = request.args.get("q", "")
    skill = request.args.get("skill", "")
    sort_by = request.args.get("sort", "overall_score")
    min_score_raw = request.args.get("min_score", "").strip()
    min_score = float(min_score_raw) if min_score_raw and min_score_raw.replace(".", "", 1).isdigit() else None

    db = get_db()
    resumes = get_all_resumes(db, search=search, skill=skill, min_score=min_score, sort_by=sort_by)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID",
        "Candidate Name",
        "Email",
        "Phone",
        "Skills Count",
        "Technical Skills",
        "Soft Skills",
        "Impact Score",
        "Brevity Score",
        "Style Score",
        "Soft Skills Score",
        "Overall Score",
        "File Format",
        "Word Count",
        "Original Filename",
        "Uploaded By",
        "Processing Time (ms)",
        "Created At",
    ])
    for r in resumes:
        writer.writerow([
            r["id"],
            r["candidate_name"],
            r.get("candidate_email") or "",
            r.get("candidate_phone") or "",
            len(r["skills"]),
            "; ".join(r["skills"]),
            "; ".join(r["soft_skills"]),
            r["impact_score"],
            r["brevity_score"],
            r["style_score"],
            r["soft_skills_score"],
            r["overall_score"],
            r["file_format"],
            r["word_count"],
            r["original_filename"],
            r.get("uploader_username", ""),
            r["processing_ms"],
            r["created_at"],
        ])

    log_activity(
        db,
        user_id=g.user["id"],
        action="CSV_EXPORTED",
        resource_type="report",
        details=f"Exported {len(resumes)} candidate records",
    )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=talentai_candidates.csv"},
    )


@main_bp.route("/architecture")
@login_required
def architecture():
    """Interactive architecture & event-driven resume processing flow page."""
    return render_template("architecture.html", skill_vocab=list(SKILL_VOCABULARY.keys()))


# --- JSON API Endpoints ---


@main_bp.route("/api/health")
def api_health():
    """Health check endpoint for Nginx/load balancer probes."""
    return jsonify({
        "status": "ok",
        "service": "TalentAI",
        "skills_vocabulary_size": len(SKILL_VOCABULARY),
    })


@main_bp.route("/api/resumes", methods=["GET", "POST"])
@login_required
def api_resumes():
    """List accessible resumes (GET) or upload & process a resume (POST)."""
    db = get_db()
    if request.method == "POST":
        file_storage = request.files.get("resume")
        try:
            resume, status = _save_and_process_upload(file_storage)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"resume": resume}), status

    if g.user["role"] == "admin":
        resumes = get_all_resumes(db)
    else:
        resumes = get_resumes_for_user(db, g.user["id"])
    return jsonify({"resumes": resumes, "count": len(resumes)})


@main_bp.route("/api/resumes/<int:resume_id>", methods=["GET", "DELETE"])
@login_required
def api_resume_detail(resume_id: int):
    """Get or delete a single resume record with RBAC enforcement."""
    db = get_db()
    resume = get_resume_by_id(db, resume_id)
    if resume is None:
        return jsonify({"error": "Resume not found"}), 404
    if not _can_access_resume(g.user, resume):
        return jsonify({"error": "Forbidden: cannot access another user's resume"}), 403

    if request.method == "DELETE":
        stored_path = Path(current_app.config["UPLOAD_FOLDER"]) / resume["stored_filename"]
        stored_path.unlink(missing_ok=True)
        delete_resume_by_id(db, resume_id)
        log_activity(db, user_id=g.user["id"], action="RESUME_DELETED", resource_type="resume", resource_id=resume_id)
        return jsonify({"deleted": True, "resume_id": resume_id})

    events = get_pipeline_events_for_resume(db, resume_id)
    return jsonify({"resume": resume, "events": events})


@main_bp.route("/api/events")
@admin_required
def api_events():
    """Return recent pipeline stage events and activity logs (HR Admin only)."""
    db = get_db()
    return jsonify({
        "pipeline_events": get_recent_pipeline_events(db, limit=30),
        "activity_logs": get_recent_activity_logs(db, limit=30),
    })
