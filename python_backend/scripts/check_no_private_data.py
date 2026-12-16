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

# The association's own figures, written the way the records write them. A number with a
# currency, a volume or a rate in it is the association's data, not code: it belongs in
# DATA_DIR, never in the repository. Searching for "جنيه" alone missed "ج.م" for weeks.
PRIVATE_CONTENT_PATTERNS = (
    (re.compile(r"ج\.م"), "a cost in Egyptian pounds (ج.م)"),
    (re.compile(r"جنيه"), "a cost in Egyptian pounds (جنيه)"),
    (re.compile(r"م³"), "a volume of compost or water (م³)"),
    (re.compile(r"كجم\s*/\s*فدان"), "a rate per feddan (كجم/فدان)"),
    (re.compile(r"(?i)sekem"), "a supplier name (SEKEM)"),
    (re.compile(r"سيكم"), "a supplier name (سيكم)"),
    (re.compile(r"صخر فوسفات"), "an input product (صخر فوسفات)"),
    # 16 Dec: the doses and rates the earlier patterns missed in flow_engine.py: cards of
    # Trichogramma per feddan, neem per litre, compost tea per feddan, a price premium.
    (
        re.compile(r"\d\s*(كارت|لتر|سم|جم|كجم|مل)\s*/\s*(فدان|لتر)"),
        "a dose or a rate per feddan or per litre",
    ),
    (re.compile(r"\+\s*\d+\s*%"), "a price premium (+N%)"),
)

# This file names the markers it looks for, so it cannot be scanned for them, and neither
# can its own test: a test that proves the guard catches "ج.م" has to write "ج.م".
SELF = Path(__file__).name
SELF_TESTS = {"test_no_private_data.py"}

# Code that has to write one of the markers because that is its job: a detector that
# recognises a price question, or a unit the app computes itself. An exemption names the
# exact line and a snippet from it, so it stops applying the moment the line moves or the
# code changes: a stale exemption fails the check instead of hiding new data. Every entry
# carries its reason, and --list-exemptions prints them for review.
EXEMPTIONS: tuple[dict[str, object], ...] = (
    {
        "path": "python_backend/main.py",
        "line": 944,
        "snippet": "(جنيه|جنية|ريال|دولار",
        "reason": "regex that recognises a question about a price; it holds no figure",
    },
    {
        "path": "python_backend/rag_pipeline.py",
        "line": 911,
        "snippet": 'cost_terms = ("جنيه", "ج.م"',
        "reason": "the words that route a question to the cost material; no figure",
    },
    {
        "path": "server/rag/axisIntent.ts",
        "line": 11,
        "snippet": '"سيكم", "sekem"',
        "reason": "seed vocabulary for the certification axis; a keyword, not a supplier record",
    },
    {
        "path": "python_backend/weather_advisory.py",
        "line": 95,
        "snippet": "م³/م³",
        "reason": "a soil-moisture unit computed from the weather, not the association's figure",
    },
    {
        "path": "python_backend/weather_advisory.py",
        "line": 99,
        "snippet": "م³ مياه للفدان",
        "reason": "unit conversion computed at request time, not association data",
    },
)


def _is_exempt(path: str, number: int, line: str) -> bool:
    for exemption in EXEMPTIONS:
        if (
            exemption["path"] == path
            and int(exemption["line"]) == number
            and str(exemption["snippet"]) in line
        ):
            return True
    return False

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
        if candidate.name == SELF or candidate.name in SELF_TESTS:
            continue
        for pattern, label in PRIVATE_CONTENT_PATTERNS:
            hits = 0
            for number, line in enumerate(text.splitlines(), start=1):
                if not pattern.search(line):
                    continue
                if _is_exempt(path, number, line):
                    continue
                problems.append(f"{path}:{number}: {label} -> {line.strip()[:140]}")
                hits += 1
                if hits >= 40:
                    problems.append(f"{path}: more than 40 lines with {label}, stopped listing")
                    break
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warn-only", action="store_true", help="report but exit 0")
    parser.add_argument(
        "--list-exemptions", action="store_true", help="print every exemption with its reason"
    )
    args = parser.parse_args()

    if args.list_exemptions:
        if not EXEMPTIONS:
            print("no exemptions")
            return 0
        for exemption in EXEMPTIONS:
            print(f"{exemption['path']}:{exemption['line']}  {exemption['reason']}")
            print(f"    must still contain: {exemption['snippet']}")
        return 0

    files = tracked_files()
    if not files:
        print("not a git repository, or git is unavailable: nothing to check")
        return 0

    problems = check_paths(files) + check_contents(files)
    if not problems:
        print(f"ok: {len(files)} tracked files, no data files, no credentials, no association figures")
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
