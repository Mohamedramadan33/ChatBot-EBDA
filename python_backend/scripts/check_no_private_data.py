#!/usr/bin/env python3
"""Refuse to commit association data, credentials or .env files.

The repository currently has the association's crop database, reference documents and
video catalogue committed in `data/`. This check exists so that once those are purged
they cannot come back, and so a `.env` or a service-account file never lands.

Usage:
    python3 python_backend/scripts/check_no_private_data.py            # exit 1 on a finding
    python3 python_backend/scripts/check_no_private_data.py --warn-only

Install as a pre-commit hook:
    ln -sf ../../python_backend/scripts/check_no_private_data.py .git/hooks/pre-commit
    chmod +x .git/hooks/pre-commit
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Files that are part of the code and safe to publish.
ALLOWED = {
    "data/README.md",
    "data/example_crop_record.csv",
    ".env.example",  # placeholders only, no values
}

FORBIDDEN_PATH_PATTERNS = (
    (re.compile(r"(^|/)knowledge-chunks\.json$"), "compiled association records"),
    (re.compile(r"^public/assets/aistudio/"), "raw association exports (form responses, video list)"),
    (re.compile(r"^data/.+\.(csv|json|pdf|md|xlsx|txt)$"), "association data file"),
    (re.compile(r"(^|/)\.env($|\.)"), "environment file"),
    (re.compile(r"(credentials|service-account|service_account).*\.json$"), "credential file"),
    (re.compile(r"\.(pem|key|p12|pfx|jks)$"), "private key or keystore"),
    (re.compile(r"\.(sqlite|sqlite3|db)$"), "local database"),
    (re.compile(r"(^|/)\.local_store/"), "local vector store"),
    # A committed Firebase web config carries a Google API key; keep it out of git and
    # inject it at build time instead.
    (re.compile(r"firebase-applet-config\.json$"), "Firebase config with an embedded API key"),
)

# Cheap but effective: real credential formats, not prose.
SECRET_PATTERNS = (
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "Google API key"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "OpenAI-style secret key"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token"),
    (re.compile(r"EAA[A-Za-z0-9]{60,}"), "Meta long-lived access token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
)


def tracked_files() -> list[str]:
    try:
        output = subprocess.run(
            ["git", "ls-files"], capture_output=True, text=True, check=True
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []
    return [line.strip() for line in output.splitlines() if line.strip()]


def check_paths(files: list[str]) -> list[str]:
    problems: list[str] = []
    for path in files:
        if path in ALLOWED:
            continue
        for pattern, label in FORBIDDEN_PATH_PATTERNS:
            if pattern.search(path):
                problems.append(f"{path}: {label}")
                break
    return problems


def check_contents(files: list[str]) -> list[str]:
    problems: list[str] = []
    for path in files:
        candidate = Path(path)
        if not candidate.is_file() or candidate.suffix.lower() in {".png", ".jpg", ".jpeg", ".pdf", ".zip"}:
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append(f"{path}: looks like a {label}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warn-only", action="store_true", help="report but exit 0")
    args = parser.parse_args()

    files = tracked_files()
    if not files:
        print("not a git repository, or git is unavailable: nothing to check")
        return 0

    problems = check_paths(files) + check_contents(files)
    if not problems:
        print(f"ok: {len(files)} tracked files, no data files, .env files or credentials")
        return 0

    print("refusing to publish these files:", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    print(
        "\nMove the data out of the repository and load it at runtime (DATA_DIR), then purge "
        "it from history. See data/README.md.",
        file=sys.stderr,
    )
    return 0 if args.warn_only else 1


if __name__ == "__main__":
    sys.exit(main())
