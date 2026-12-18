"""WSGI entry point for Gunicorn and local development server."""

import os

from talentai import create_app


app = create_app()

if __name__ == "__main__":
    host = os.environ.get("TALENTAI_HOST", "127.0.0.1")
    port = int(os.environ.get("TALENTAI_PORT", "5000"))
    debug = os.environ.get("TALENTAI_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)
