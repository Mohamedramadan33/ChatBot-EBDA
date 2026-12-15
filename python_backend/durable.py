"""The two records that must outlive a restart: a registration and a rating.

The Space's own disk is wiped on every restart and rebuild, so the SQLite copy and the
local JSONL are a working copy, not the record. Each record is written twice:

* a row in the association's Google Sheet, written through a small Apps Script web app the
  association owns (no Google Cloud project, no service account, no sharing a sheet with a
  robot account);
* its own file in the private dataset (`registrations/<id>.json`, `feedback/<id>.jsonl`),
  which is the permanent log. One file per record, never a shared file that two writers
  download and rewrite, because that loses one of them.

Nothing here reports a success it did not see: `save()` returns True only when at least one
durable sink accepted the record. Callers must show "saved" only on True.
"""
from __future__ import annotations

import json
import os
import uuid
from typing import Any

import httpx

RECORD_KINDS = ("registration", "feedback")
DATASET_FOLDERS = {"registration": "registrations", "feedback": "feedback"}
DATASET_SUFFIX = {"registration": ".json", "feedback": ".jsonl"}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _record_id(kind: str, record: dict[str, Any]) -> str:
    """A stable name for the record's own file. Two writers never share one."""
    if kind == "registration":
        return str(record.get("registration_id") or uuid.uuid4().hex)
    stamp = str(record.get("time") or "").replace(":", "").replace("-", "")
    return f"{stamp}-{uuid.uuid4().hex[:8]}" if stamp else uuid.uuid4().hex


WEBHOOK_TIMEOUT_SECONDS = float(os.environ.get("RECORDS_WEBHOOK_TIMEOUT_SECONDS", "10"))


def _save_to_webhook(kind: str, record: dict[str, Any]) -> bool:
    """POST the record to the association's Apps Script web app, which appends the row.

    The script answers {"ok": true} only when the row is in the sheet. Anything else (a
    rejected secret, a 500, a timeout) counts as not saved, because the caller tells the
    farmer the record was saved and that must never be a guess.
    """
    url = _env("RECORDS_WEBHOOK_URL")
    if not url:
        return False
    secret = _env("RECORDS_WEBHOOK_SECRET")
    try:
        response = httpx.post(
            url,
            json={"secret": secret, "kind": kind, "record": record},
            timeout=WEBHOOK_TIMEOUT_SECONDS,
            follow_redirects=True,
        )
    except Exception as exc:  # noqa: BLE001 - a timeout is a failed save, not a crash
        print(f"{kind} webhook failed: {type(exc).__name__}: {exc}", flush=True)
        return False
    if response.status_code != 200:
        print(f"{kind} webhook answered {response.status_code}", flush=True)
        return False
    try:
        body = response.json()
    except Exception:
        body = {}
    if not isinstance(body, dict) or body.get("ok") is not True:
        print(f"{kind} webhook did not confirm the row: {str(body)[:200]}", flush=True)
        return False
    return True


def _save_to_dataset(kind: str, record: dict[str, Any]) -> bool:
    token = _env("HF_WRITE_TOKEN")
    repo = _env("RECORDS_REPO", "mohamed-ramadan11/ebda-feedback")
    if not token or not repo:
        return False
    try:
        from huggingface_hub import HfApi

        folder = DATASET_FOLDERS[kind]
        suffix = DATASET_SUFFIX[kind]
        name = f"{folder}/{_record_id(kind, record)}{suffix}"
        body = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        HfApi(token=token).upload_file(
            path_or_fileobj=body,
            path_in_repo=name,
            repo_id=repo,
            repo_type="dataset",
            commit_message=f"A {kind} record",
        )
        return True
    except Exception as exc:  # noqa: BLE001 - the sheet may still take the record
        print(f"{kind} dataset write failed: {type(exc).__name__}: {exc}", flush=True)
        return False


def save(kind: str, record: dict[str, Any]) -> bool:
    """Write the record where it survives a restart. True only if a durable sink took it."""
    if kind not in RECORD_KINDS:
        raise ValueError(f"unknown record kind: {kind}")
    written = [_save_to_webhook(kind, record), _save_to_dataset(kind, record)]
    return any(written)


def configured(kind: str) -> bool:
    """Whether this deployment can store that kind of record durably at all."""
    return bool(_env("RECORDS_WEBHOOK_URL")) or bool(_env("HF_WRITE_TOKEN"))
