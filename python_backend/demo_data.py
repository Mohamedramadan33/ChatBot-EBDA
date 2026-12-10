"""The two association-level domains, seeded from the demo records until the real ones land.

The association's crop files cover the growing and the diseases. Its own services (membership,
fees, support) and its guidance (what a farmer does when a disease hits) are separate
records, and the bot has to answer on all four fronts from the first day. This module copies
the synthetic demo records in `demo_data/` into the data directory so those two fronts have
something to retrieve from.

The rule is deliberately narrow, because demo numbers must never stand in for the
association's real ones:

* files are copied only when the data directory holds **no real file** (a file whose name
  does not start with `demo_`);
* `DEMO_DATA=0` turns the seeding off;
* once the association's real services and guidance files are in the data directory, the
  seeding is skipped, and nothing else has to change: the chunker reads the axis from each
  heading, so dropping the files in is the whole migration.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any

logger = logging.getLogger("agripulse")

DEMO_PREFIX = "demo_"
# The formats the chunker reads. Anything else in the data directory is not a record.
RECORD_SUFFIXES = {".md", ".txt", ".csv", ".json", ".xlsx", ".xls", ".pdf"}


def demo_source_dir() -> Path:
    """Where the bundled demo records live, in the checkout or in the installed package."""
    return Path(__file__).resolve().parents[1] / "demo_data"


def enabled() -> bool:
    flag = os.environ.get("DEMO_DATA", "1").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def real_files(data_dir: str | Path) -> list[str]:
    """Records in the data directory that are not demo copies."""
    folder = Path(data_dir)
    if not folder.is_dir():
        return []
    return sorted(
        item.name
        for item in folder.iterdir()
        if item.is_file()
        and item.suffix.lower() in RECORD_SUFFIXES
        and not item.name.startswith(DEMO_PREFIX)
    )


def seed(data_dir: str | Path) -> dict[str, Any]:
    """Copy the demo records in when there is nothing real to read instead.

    Returns what it did, so the start-up log says plainly whether the answers a member gets
    today come from the association's own files or from the demo ones.
    """
    folder = Path(data_dir)
    source = demo_source_dir()
    if not enabled():
        return {"seeded": 0, "reason": "DEMO_DATA is off"}
    if not source.is_dir():
        return {"seeded": 0, "reason": f"no demo records at {source}"}
    existing = real_files(folder)
    if existing:
        logger.info(
            "Real records found in %s (%s), so the demo records are not seeded.",
            folder,
            ", ".join(existing[:3]),
        )
        return {"seeded": 0, "reason": "real files present", "real_files": existing[:5]}

    folder.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for item in sorted(source.glob(f"{DEMO_PREFIX}*.md")):
        target = folder / item.name
        try:
            shutil.copyfile(item, target)
            copied.append(item.name)
        except Exception as exc:
            logger.error("Could not seed the demo record %s: %s", item.name, exc)
    if copied:
        logger.info(
            "Seeded %s demo records into %s (services and guidance only; DEMO_DATA=0 turns this off).",
            len(copied),
            folder,
        )
    return {"seeded": len(copied), "files": copied, "reason": "no real files yet"}
