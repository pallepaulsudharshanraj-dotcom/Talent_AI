TALENTAI STARTER PROJECT
========================

1. Install Python 3.11 or 3.12 (recommended for a beginner-friendly setup).
2. Open this folder in VS Code.
3. Open Terminal > New Terminal.
4. Create a virtual environment:
   py -m venv .venv
5. Activate it on Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   If PowerShell blocks activation, use Command Prompt:
   .venv\Scripts\activate.bat
6. Install packages:
   python -m pip install -r requirements.txt
7. Run:
   python app.py
8. Open this address in your browser:
   http://127.0.0.1:5000

DEMO LOGIN ACCOUNTS
Admin: admin / Admin@123
Standard user: student / Student@123

IMPORTANT
- Change demo passwords and the Flask secret key before any real deployment.
- This is an educational prototype. The score uses transparent keyword/format heuristics,
  not a validated AI model. Do not use it to make real hiring decisions.
- Scanned/image-only PDFs are not OCR processed in this starter.
- Uploaded files are processed and their extracted text is not retained.
- For production, add CSRF protection, stronger account management, HTTPS, secure
  deployment configuration, malware scanning, retention controls and audit review.
- Gunicorn is generally used on Linux production servers; Nginx sits in front as a
  reverse proxy. The Flask development server is only for local testing.
