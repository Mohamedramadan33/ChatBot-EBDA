"""The two records that must outlive a restart: a registration and a rating.

The Space's own disk is wiped on every restart and rebuild, so the SQLite copy and the
local JSONL are a working copy, not the record. Each record is written twice:

* a row in the association's Google Sheet, which is what a person reads;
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
from pathlib import Path
from typing import Any

SHEET_TABS = {
    "registration": ("REGISTRATIONS_SHEET_ID", "REGISTRATIONS_SHEET_TAB", "registrations"),
    "feedback": ("FEEDBACK_SHEET_ID", "FEEDBACK_SHEET_TAB", "feedback"),
}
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


def _service_account_credentials():
    """The service-account JSON, or a path to it. None when the deployment has none."""
    raw = _env("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        return None
    from google.oauth2.service_account import Credentials

    info = json.loads(raw) if raw.lstrip().startswith("{") else json.loads(
        Path(raw).read_text(encoding="utf-8")
    )
    return Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )


def _save_to_sheet(kind: str, record: dict[str, Any]) -> bool:
    sheet_var, tab_var, default_tab = SHEET_TABS[kind]
    sheet_id = _env(sheet_var)
    if not sheet_id:
        return False
    try:
        import gspread

        credentials = _service_account_credentials()
        if credentials is None:
            return False
        tab = _env(tab_var, default_tab) or default_tab
        sheet = gspread.authorize(credentials).open_by_key(sheet_id).worksheet(tab)
        # The column order matches the header row of each sheet exactly:
        # registrations: time, name, phone, governorate, land_area_feddan, crops, language
        # feedback:      time, language, crop, question, answer, verdict, reason
        if kind == "registration":
            row = [
                record.get("created_at", ""),
                record.get("full_name", ""),
                record.get("phone", ""),
                record.get("governorate", ""),
                record.get("land_area_feddan", ""),
                record.get("current_crops", ""),
                record.get("language", ""),
            ]
        else:
            row = [
                record.get("time", ""),
                record.get("language", ""),
                record.get("crop", ""),
                record.get("question", ""),
                record.get("answer", ""),
                record.get("verdict", "wrong"),
                record.get("reason", ""),
            ]
        sheet.append_row(row, value_input_option="RAW")
        return True
    except Exception as exc:  # noqa: BLE001 - the dataset may still take the record
        print(f"{kind} sheet write failed: {type(exc).__name__}: {exc}", flush=True)
        return False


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
    if kind not in SHEET_TABS:
        raise ValueError(f"unknown record kind: {kind}")
    written = [_save_to_sheet(kind, record), _save_to_dataset(kind, record)]
    return any(written)


def configured(kind: str) -> bool:
    """Whether this deployment can store that kind of record durably at all."""
    sheet_var = SHEET_TABS[kind][0]
    return bool(_env(sheet_var)) or bool(_env("HF_WRITE_TOKEN"))
