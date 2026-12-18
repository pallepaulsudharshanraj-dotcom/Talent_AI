# TalentAI – Event-Driven Talent Extraction Pipeline

TalentAI is a Flask-based, event-driven web application that ingests resumes (`.pdf`, `.docx`, `.txt`), extracts normalized text using `PyPDF2` and `python-docx`, runs a regex-based NLP engine across a **24-skill technical vocabulary**, scores every candidate across **Impact**, **Brevity**, **Style**, and **Soft Skills**, logs pipeline stage latencies, and enforces **Role-Based Access Control (RBAC)** with **CSV export** for HR Admins.

## Project Structure

```text
TalentAI/
├── talentai/
│   ├── __init__.py            # Flask app factory & error handlers
│   ├── config.py              # Environment configuration
│   ├── db.py                  # SQLite schema, repository helpers & demo seeding
│   ├── auth.py                # Auth routes & RBAC decorators (@login_required, @admin_required)
│   ├── routes.py              # Dashboards, upload, CSV export, and JSON API
│   ├── pipeline/
│   │   ├── events.py          # EventBus & PipelineEvent definitions
│   │   ├── extractor.py       # PDF (PyPDF2), DOCX (python-docx), TXT extractor
│   │   ├── nlp_parser.py      # Regex NLP parser + 24-skill vocabulary
│   │   ├── scorer.py          # Multi-dimensional scoring model
│   │   └── orchestrator.py    # Event-driven pipeline stage wiring
│   ├── templates/             # Jinja2 HTML views
│   └── static/                # CSS & JS assets
├── deploy/
│   ├── nginx.conf             # Production Nginx reverse-proxy config
│   └── talentai.service       # Systemd service unit for Gunicorn
├── tests/
│   └── test_pipeline.py       # Unit, RBAC, integration & latency tests
├── gunicorn.conf.py           # Gunicorn worker configuration
├── wsgi.py                    # WSGI entry point
└── requirements.txt
```

## Event-Driven Processing Flow

1. `resume.uploaded` — File validated & persisted; correlation ID generated.
2. `text.extracted` — `PyPDF2`, `python-docx`, or UTF-8 decoder extracts text and counts.
3. `profile.parsed` — Regex NLP extracts candidate name, email, phone, sections, and 24-skill matches.
4. `resume.scored` — Multi-dimensional scorer computes Impact (30%), Brevity (20%), Style (25%), Soft Skills (25%), and Overall Talent Score.
5. `pipeline.completed` — Structured record, stage events, and activity logs persist to the database.

## Quick Start (Local Development)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python wsgi.py
```

Open `http://127.0.0.1:5000`.

### Seeded Demo Accounts
- **HR Admin**: `admin@talentai.local` / `Admin@123`
- **Standard User**: `user@talentai.local` / `User@123`

## Running Tests

```bash
pytest -v
```

## Production Deployment (Gunicorn + Nginx)

1. Copy the application to `/opt/talentai`, install dependencies in `/opt/talentai/.venv`, and set `TALENTAI_SECRET_KEY`.
2. Install the systemd unit:
   ```bash
   sudo cp deploy/talentai.service /etc/systemd/system/talentai.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now talentai
   ```
3. Configure Nginx:
   ```bash
   sudo cp deploy/nginx.conf /etc/nginx/sites-available/talentai
   sudo ln -s /etc/nginx/sites-available/talentai /etc/nginx/sites-enabled/talentai
   sudo nginx -t && sudo systemctl reload nginx
   ```
