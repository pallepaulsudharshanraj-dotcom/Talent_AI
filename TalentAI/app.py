import os, re, csv, io, sqlite3
from functools import wraps
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from PyPDF2 import PdfReader
from docx import Document

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
DB_PATH = os.path.join(BASE_DIR, "talentai.db")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("TALENTAI_SECRET", "change-this-development-secret")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
ALLOWED = {"pdf", "docx", "txt"}

SKILLS = [
    "python", "java", "javascript", "typescript", "c", "c++", "c#", "html",
    "css", "react", "angular", "node.js", "flask", "django", "sql", "mysql",
    "mongodb", "aws", "azure", "docker", "kubernetes", "git", "machine learning",
    "data analysis"
]

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE,
            password TEXT NOT NULL, role TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS candidates(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER,
            filename TEXT, name TEXT, email TEXT, phone TEXT, skills TEXT,
            impact INTEGER, brevity INTEGER, style INTEGER, soft_skills INTEGER,
            total INTEGER, created_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS activity(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            action TEXT, details TEXT, created_at TEXT)""")
        con.execute("INSERT OR IGNORE INTO users(username,password,role) VALUES(?,?,?)",
                    ("admin", generate_password_hash("Admin@123"), "admin"))
        con.execute("INSERT OR IGNORE INTO users(username,password,role) VALUES(?,?,?)",
                    ("student", generate_password_hash("Student@123"), "user"))

init_db()

def log_action(user_id, action, details=""):
    with db() as con:
        con.execute("INSERT INTO activity(user_id,action,details,created_at) VALUES(?,?,?,?)",
                    (user_id, action, details, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Admin access is required.")
            return redirect(url_for("dashboard"))
        return fn(*args, **kwargs)
    return wrapper

def extract_text(path, extension):
    if extension == "pdf":
        reader = PdfReader(path)
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if extension == "docx":
        doc = Document(path)
        return "\n".join(p.text for p in doc.paragraphs)
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def parse_resume(text):
    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    phone_match = re.search(r"(?:\+?\d[\d\s().-]{7,}\d)", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    name = "Not detected"
    for line in lines[:8]:
        if "@" not in line and not re.search(r"\d", line) and len(line.split()) in (2, 3, 4):
            if not any(word.lower() in line.lower() for word in ["resume", "curriculum", "profile"]):
                name = line[:80]
                break
    lower = text.lower()
    found = [skill for skill in SKILLS if re.search(r"(?<![a-z0-9+#.])" + re.escape(skill) + r"(?![a-z0-9+#.])", lower)]
    return name, (email_match.group(0) if email_match else "Not detected"), (phone_match.group(0).strip() if phone_match else "Not detected"), found

def score_resume(text, skills):
    words = re.findall(r"\b[\w+#.]+\b", text)
    word_count = len(words)
    # Transparent demo heuristics; these are not a validated hiring assessment.
    impact = min(100, 35 + 10 * len(re.findall(r"\b(achieved|built|developed|improved|led|created|increased|reduced)\b", text, re.I)))
    brevity = 90 if 250 <= word_count <= 900 else (70 if word_count < 250 else 60)
    style = min(100, 40 + 10 * sum(bool(re.search(p, text, re.I)) for p in [r"\beducation\b", r"\bexperience\b", r"\bskills\b", r"\bprojects?\b", r"\bcertifications?\b", r"\bsummary\b"]))
    soft = min(100, 40 + 15 * sum(bool(re.search(r"\b" + s + r"\b", text, re.I)) for s in ["communication", "teamwork", "leadership", "problem solving"]))
    total = round((impact + brevity + style + soft) / 4)
    return impact, brevity, style, soft, total

@app.route("/")
def home():
    return render_template("home.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session.update(user_id=user["id"], username=user["username"], role=user["role"])
            log_action(user["id"], "login", "User signed in")
            return redirect(url_for("dashboard"))
        flash("Incorrect username or password.")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    log_action(session["user_id"], "logout", "User signed out")
    session.clear()
    return redirect(url_for("home"))

@app.route("/dashboard")
@login_required
def dashboard():
    with db() as con:
        if session["role"] == "admin":
            rows = con.execute("SELECT candidates.*, users.username FROM candidates LEFT JOIN users ON candidates.owner_id=users.id ORDER BY candidates.id DESC").fetchall()
            count = con.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
            activities = con.execute("SELECT activity.*, users.username FROM activity LEFT JOIN users ON activity.user_id=users.id ORDER BY activity.id DESC LIMIT 8").fetchall()
        else:
            rows = con.execute("SELECT * FROM candidates WHERE owner_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
            count = len(rows)
            activities = []
    return render_template("dashboard.html", candidates=rows, count=count, activities=activities)

@app.route("/upload", methods=["POST"])
@login_required
def upload():
    file = request.files.get("resume")
    if not file or not file.filename:
        flash("Please choose a resume file.")
        return redirect(url_for("dashboard"))
    filename = secure_filename(file.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        flash("Only PDF, DOCX and TXT files are supported.")
        return redirect(url_for("dashboard"))
    saved_name = f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{filename}"
    path = os.path.join(UPLOAD_DIR, saved_name)
    file.save(path)
    try:
        text = extract_text(path, ext)
        if not text.strip():
            raise ValueError("No readable text found. Scanned PDFs need OCR, which is not included in this starter.")
        name, email, phone, skills = parse_resume(text)
        impact, brevity, style, soft, total = score_resume(text, skills)
        with db() as con:
            con.execute("""INSERT INTO candidates(owner_id,filename,name,email,phone,skills,impact,brevity,style,soft_skills,total,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (session["user_id"], filename, name, email, phone, ", ".join(skills),
                 impact, brevity, style, soft, total, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        log_action(session["user_id"], "resume_processed", filename)
        flash("Resume processed successfully.")
    except Exception as exc:
        if os.path.exists(path):
            os.remove(path)
        flash(f"Could not process resume: {exc}")
    return redirect(url_for("dashboard"))

@app.route("/export")
@admin_required
def export_csv():
    with db() as con:
        rows = con.execute("SELECT id,name,email,phone,skills,impact,brevity,style,soft_skills,total,created_at FROM candidates ORDER BY id DESC").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID","Name","Email","Phone","Skills","Impact","Brevity","Style","Soft Skills","Total Score","Uploaded At"])
    for row in rows:
        writer.writerow(list(row))
    mem = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    mem.seek(0)
    return send_file(mem, mimetype="text/csv", as_attachment=True, download_name="talentai_candidates.csv")

@app.errorhandler(413)
def too_large(_):
    flash("File is too large. Maximum upload size is 5 MB.")
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    app.run(debug=True)
