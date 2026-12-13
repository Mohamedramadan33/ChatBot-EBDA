"""A key that is present but rejected must not break the turn or lie about it.

A wrong, expired or quota-exhausted key is a normal failure: the farmer still gets the
passage from the association files, and the reason is recorded so /api/health can say
the model refused instead of reporting generation as healthy.
"""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
from pathlib import Path

import pytest

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")

pytestmark = pytest.mark.skipif(
    not (DATA / "association_plants_database.csv").exists(),
    reason="association data files are not present",
)


class _RaisingModels:
    def generate_content(self, **_kwargs):
        raise RuntimeError("400 INVALID_ARGUMENT: API key not valid. Please pass a valid API key.")


class _FakeClient:
    models = _RaisingModels()


@pytest.fixture(scope="module")
def main_module(tmp_path_factory):
    workdir = tmp_path_factory.mktemp("gen_fallback")
    os.environ.update(
        {
            "DATA_DIR": str(DATA),
            "CHUNK_DB_PATH": str(workdir / "chunks.db"),
            "SQLITE_DB_PATH": str(workdir / "app.db"),
            "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
            "META_APP_SECRET": "test-meta-app-secret",
            "GEMINI_API_KEY": "",
        }
    )
    for name in [module for module in list(sys.modules) if module.startswith("python_backend")]:
        del sys.modules[name]
    main = importlib.import_module("python_backend.main")
    main.rag_pipeline.ingest_directory()
    return main


def test_rejected_key_still_answers_from_the_files(main_module, monkeypatch):
    monkeypatch.setattr(main_module, "genai_client", _FakeClient())
    monkeypatch.setattr(main_module, "GENERATION_ERROR", None)

    turn = asyncio.run(
        main_module.run_advisor_turn(
            session_id="genfallback:1",
            user_message="حبة البركة بيتسقى إزاي؟",
            channel="whatsapp",
            external_user_id="test-user",
            present_options=False,
        )
    )

    assert turn["has_evidence"] is True
    assert "مقتطف بدون موديل توليد" in turn["answer"], "the extractive fallback answers the turn"
    assert turn["citations"], "and it still cites the association file"
    assert main_module.GENERATION_ERROR and "API key not valid" in main_module.GENERATION_ERROR
