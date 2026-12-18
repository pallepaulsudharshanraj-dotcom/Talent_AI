"""Automated test suite evaluating extraction, NLP accuracy, scoring, RBAC, and performance."""

import csv
import io
from pathlib import Path
import time

from docx import Document
import pytest

from talentai import create_app
from talentai.config import TestConfig
from talentai.db import create_user, get_connection
from talentai.pipeline.extractor import ExtractionError, extract_text
from talentai.pipeline.nlp_parser import SKILL_VOCABULARY, parse_resume_text
from talentai.pipeline.scorer import score_resume


def _build_minimal_pdf(text_lines: list[str]) -> bytes:
    """Construct a valid single-page PDF byte stream readable by PyPDF2 without external libs."""
    escaped = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in text_lines
    ]
    ops = ["BT", "/F1 11 Tf", "50 750 Td", "14 TL"]
    for idx, line in enumerate(escaped):
        if idx == 0:
            ops.append(f"({line}) Tj")
        else:
            ops.append(f"T* ({line}) Tj")
    ops.append("ET")
    stream_bytes = "\n".join(ops).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("latin-1")
    )
    return bytes(pdf)


STRONG_RESUME_TEXT = """
Priya Sharma
priya.sharma@example.com | +1 (415) 890-2345

Summary
Senior Cloud & Backend Engineer with 6+ years of experience building scalable event-driven systems.

Experience
- Architected and deployed a Python, Flask, and AWS resume pipeline that reduced screening time by 65% for 1200+ applicants.
- Led a cross-functional team of 5 engineers to migrate microservices onto Docker and Kubernetes with Terraform IaC.
- Optimized SQL queries in PostgreSQL and implemented CI/CD with GitHub Actions, improving release velocity by 3x.
- Mentored junior developers and collaborated with stakeholders to resolve critical production bottlenecks.

Skills
Python, Flask, FastAPI, SQL, NoSQL, AWS, Docker, Kubernetes, Terraform, Linux, Git, CI/CD, Machine Learning, React

Education
B.S. in Computer Science, State University (2018 - 2022)
""".strip()


@pytest.fixture()
def app(tmp_path):
    db_path = tmp_path / "test_talentai.db"
    upload_dir = tmp_path / "uploads"
    test_app = create_app(
        TestConfig,
        config_overrides={
            "DATABASE_PATH": str(db_path),
            "UPLOAD_FOLDER": str(upload_dir),
        },
    )

    conn = get_connection(str(db_path))
    try:
        create_user(conn, "admin_user", "admin@test.local", "AdminPass123!", role="admin")
        create_user(conn, "alice", "alice@test.local", "AlicePass123!", role="user")
        create_user(conn, "bob", "bob@test.local", "BobPass123!", role="user")
    finally:
        conn.close()

    return test_app


def _login(client, email: str, password: str):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )


def test_skill_vocabulary_has_24_skills():
    assert len(SKILL_VOCABULARY) == 24


def test_multi_format_extraction_pdf_docx_txt(tmp_path):
    # TXT
    txt_file = tmp_path / "resume.txt"
    txt_file.write_text(STRONG_RESUME_TEXT, encoding="utf-8")
    txt_res = extract_text(txt_file)
    assert txt_res.file_format == "txt"
    assert "Priya Sharma" in txt_res.text
    assert txt_res.word_count > 50

    # DOCX (including table text)
    docx_file = tmp_path / "resume.docx"
    doc = Document()
    doc.add_paragraph("Priya Sharma")
    doc.add_paragraph("priya.sharma@example.com | +1 415-890-2345")
    tbl = doc.add_table(rows=1, cols=2)
    tbl.cell(0, 0).text = "Skills"
    tbl.cell(0, 1).text = "Python, Flask, AWS, Docker"
    doc.save(str(docx_file))
    docx_res = extract_text(docx_file)
    assert docx_res.file_format == "docx"
    assert "Priya Sharma" in docx_res.text
    assert "Docker" in docx_res.text

    # PDF via PyPDF2
    pdf_file = tmp_path / "resume.pdf"
    pdf_file.write_bytes(
        _build_minimal_pdf([
            "Priya Sharma",
            "priya.sharma@example.com | 415-890-2345",
            "Skills: Python, Flask, AWS, Kubernetes, SQL",
        ])
    )
    pdf_res = extract_text(pdf_file)
    assert pdf_res.file_format == "pdf"
    assert pdf_res.page_count == 1
    assert "Priya Sharma" in pdf_res.text
    assert "Kubernetes" in pdf_res.text


def test_extraction_rejects_invalid_format_and_empty_file(tmp_path):
    bad_ext = tmp_path / "resume.exe"
    bad_ext.write_text("binary", encoding="utf-8")
    with pytest.raises(ExtractionError):
        extract_text(bad_ext)

    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_text("   \n ", encoding="utf-8")
    with pytest.raises(ExtractionError):
        extract_text(empty_txt)


def test_nlp_parser_extracts_contact_and_skills():
    sample = """
    CURRICULUM VITAE
    ALEXANDER CHEN | alex.chen@devmail.io | +91 98765 43210
    Experience (2020 - 2024)
    Built APIs with Python, JS, TypeScript, C++, C#, Go, PostgreSQL, MongoDB, React, Node.js, K8s, CI/CD.
    """
    profile = parse_resume_text(sample)
    assert profile.candidate_name == "Alexander Chen"
    assert profile.email == "alex.chen@devmail.io"
    assert profile.phone == "+91 98765 43210"
    for expected in ["Python", "JavaScript", "TypeScript", "C++", "C#", "Go", "SQL", "NoSQL", "React", "Node.js", "Kubernetes", "CI/CD"]:
        assert expected in profile.skills


def test_scoring_model_differentiates_strong_vs_weak_resume():
    strong_profile = parse_resume_text(STRONG_RESUME_TEXT)
    strong_score = score_resume(STRONG_RESUME_TEXT, len(STRONG_RESUME_TEXT.split()), strong_profile)

    weak_text = "looking for job knows coding"
    weak_profile = parse_resume_text(weak_text)
    weak_score = score_resume(weak_text, len(weak_text.split()), weak_profile)

    assert strong_score.overall_score >= 70.0
    assert strong_score.impact_score > weak_score.impact_score
    assert strong_score.style_score > weak_score.style_score
    assert strong_score.soft_skills_score > weak_score.soft_skills_score
    assert strong_score.overall_score > weak_score.overall_score + 35.0
    assert len(weak_score.feedback) >= 2


def test_rbac_isolation_pipeline_events_and_csv_export(app):
    alice_client = app.test_client()
    bob_client = app.test_client()
    admin_client = app.test_client()

    # Unauthenticated access is blocked
    assert alice_client.get("/dashboard").status_code == 302
    assert alice_client.get("/api/resumes").status_code == 401

    # Alice uploads a resume
    assert _login(alice_client, "alice@test.local", "AlicePass123!").status_code == 302
    upload_resp = alice_client.post(
        "/api/resumes",
        data={"resume": (io.BytesIO(STRONG_RESUME_TEXT.encode("utf-8")), "priya_resume.txt")},
        content_type="multipart/form-data",
    )
    assert upload_resp.status_code == 201
    alice_resume = upload_resp.get_json()["resume"]
    alice_resume_id = alice_resume["id"]
    assert alice_resume["candidate_name"] == "Priya Sharma"
    assert alice_resume["overall_score"] >= 70.0

    # Alice can view her own resume & pipeline events
    detail_json = alice_client.get(f"/api/resumes/{alice_resume_id}").get_json()
    event_types = [e["event_type"] for e in detail_json["events"]]
    assert event_types == [
        "resume.uploaded",
        "text.extracted",
        "profile.parsed",
        "resume.scored",
        "pipeline.completed",
    ]

    # Alice cannot access admin endpoints or CSV export
    assert alice_client.get("/admin").status_code == 403
    assert alice_client.get("/admin/export.csv").status_code == 403
    assert alice_client.get("/api/events").status_code == 403

    # Bob cannot view or delete Alice's resume
    assert _login(bob_client, "bob@test.local", "BobPass123!").status_code == 302
    assert bob_client.get(f"/resumes/{alice_resume_id}").status_code == 403
    assert bob_client.get(f"/api/resumes/{alice_resume_id}").status_code == 403
    assert bob_client.delete(f"/api/resumes/{alice_resume_id}").status_code == 403
    assert bob_client.get("/api/resumes").get_json()["count"] == 0

    # Bob uploads a DOCX resume
    docx_buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("Jordan Lee")
    doc.add_paragraph("jordan.lee@example.com | (555) 234-5678")
    doc.add_paragraph("Experience\nDeveloped Python and Django services with Git and Linux.")
    doc.save(docx_buf)
    docx_buf.seek(0)

    bob_upload = bob_client.post(
        "/api/resumes",
        data={"resume": (docx_buf, "jordan.docx")},
        content_type="multipart/form-data",
    )
    assert bob_upload.status_code == 201

    # Admin sees all resumes, activity logs, and can export CSV
    assert _login(admin_client, "admin@test.local", "AdminPass123!").status_code == 302
    assert admin_client.get("/admin").status_code == 200
    all_json = admin_client.get("/api/resumes").get_json()
    assert all_json["count"] == 2

    csv_resp = admin_client.get("/admin/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    rows = list(csv.reader(io.StringIO(csv_resp.get_data(as_text=True))))
    assert rows[0][1] == "Candidate Name"
    exported_names = {row[1] for row in rows[1:]}
    assert exported_names == {"Priya Sharma", "Jordan Lee"}


def test_pipeline_response_time_performance(app):
    client = app.test_client()
    _login(client, "alice@test.local", "AlicePass123!")

    pdf_bytes = _build_minimal_pdf([
        "Maya Patel",
        "maya.patel@example.com | +1 650-555-0199",
        "Experience: Engineered Python Flask AWS Docker CI/CD pipelines reducing latency by 40%.",
    ])

    t0 = time.perf_counter()
    resp = client.post(
        "/api/resumes",
        data={"resume": (io.BytesIO(pdf_bytes), "maya.pdf")},
        content_type="multipart/form-data",
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert resp.status_code == 201
    assert elapsed_ms < 2000.0
