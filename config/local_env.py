"""
Makes sure a local `.env` settings file exists.

`python manage.py ...` calls ensure_env_file() before Django starts. If there is
no `.env` yet, it copies `.env.example` and fills in a fresh random
DJANGO_SECRET_KEY, so on your own computer you never have to export
DJANGO_SECRET_KEY or DJANGO_DEBUG by hand.

The live server is started differently (wsgi.py), so it never gets a
`.env` made for it: there you create `.env` yourself with DJANGO_DEBUG=False.
"""

import secrets
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
EXAMPLE_FILE = BASE_DIR / ".env.example"


def ensure_env_file():
    if ENV_FILE.exists() or not EXAMPLE_FILE.exists():
        return
    lines = []
    for line in EXAMPLE_FILE.read_text().splitlines():
        if line.startswith("DJANGO_SECRET_KEY="):
            line = f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}"
        lines.append(line)
    ENV_FILE.write_text("\n".join(lines) + "\n")
    print(f"Created {ENV_FILE.name} for this computer (debug mode on, local SQLite database). "
          "Edit it to change settings.", file=sys.stderr)
