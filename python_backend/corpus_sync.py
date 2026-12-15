"""The corpus lives in a private dataset, never in this repository.

This Space is public, so its own git history must stay free of the association's material.
At startup the app pulls the six files from the private dataset into ./data with a read
token kept in the Space's secrets. Without that token the app still starts: it just has
nothing to answer from, and the page says so.
"""
from __future__ import annotations

import os
from pathlib import Path

DATASET_ID = os.environ.get("CORPUS_DATASET", "mohamed-ramadan11/ebda-corpus")

CORPUS_FILES = (
    "00_ebda_about.md",
    "02_ebda_videos.csv",
    "anise_organic_production.pdf",
    "collected_data_for_chatbot.xlsx",
    "onion_organic_production.pdf",
    "tomato_organic_guide.pdf",
)

TOKEN_ENVS = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "CORPUS_TOKEN")


def _token() -> str:
    for name in TOKEN_ENVS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def sync(destination: str | Path | None = None) -> dict:
    """Copy the corpus into the data folder. Returns what happened, never raises."""
    target = Path(destination or os.environ.get("DATA_DIR", "./data"))
    token = _token()
    if not token:
        return {
            "ok": False,
            "reason": "no token: set a read token for the private dataset in this Space's secrets",
            "files": [],
        }
    target.mkdir(parents=True, exist_ok=True)
    try:
        from huggingface_hub import hf_hub_download
    except Exception as exc:  # noqa: BLE001 - the app must start even without the client
        return {"ok": False, "reason": f"huggingface_hub missing: {exc}", "files": []}

    fetched: list[str] = []
    for name in CORPUS_FILES:
        try:
            hf_hub_download(
                repo_id=DATASET_ID,
                filename=name,
                repo_type="dataset",
                token=token,
                local_dir=str(target),
            )
            fetched.append(name)
        except Exception as exc:  # noqa: BLE001 - one missing file must not stop the rest
            print(f"corpus_sync: {name} failed: {type(exc).__name__}: {exc}", flush=True)
    return {"ok": len(fetched) == len(CORPUS_FILES), "reason": "", "files": fetched}
