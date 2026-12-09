"""Webhook security: signatures are checked, and everything fails closed."""
from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

import pytest
from fastapi import HTTPException

from python_backend.channels import parse_payload, verify_meta_signature, verify_meta_webhook

SECRET = "test-app-secret"
BODY = b'{"object":"whatsapp_business_account","entry":[]}'


def _sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_valid_signature_is_accepted():
    verify_meta_signature(BODY, _sign(BODY), SECRET)


def test_wrong_signature_is_rejected():
    with pytest.raises(HTTPException) as excinfo:
        verify_meta_signature(BODY, _sign(b"other body"), SECRET)
    assert excinfo.value.status_code == 403


def test_missing_signature_is_rejected():
    with pytest.raises(HTTPException) as excinfo:
        verify_meta_signature(BODY, None, SECRET)
    assert excinfo.value.status_code == 403


def test_malformed_signature_is_rejected():
    for header in ("md5=abc", "sha256", "=abc", "sha1=abc"):
        with pytest.raises(HTTPException) as excinfo:
            verify_meta_signature(BODY, header, SECRET)
        assert excinfo.value.status_code == 403


def test_missing_app_secret_refuses_traffic():
    with pytest.raises(HTTPException) as excinfo:
        verify_meta_signature(BODY, _sign(BODY), "")
    assert excinfo.value.status_code == 503


def test_handshake_without_configured_token_fails_closed():
    with pytest.raises(HTTPException) as excinfo:
        verify_meta_webhook("subscribe", "anything", "challenge", "")
    assert excinfo.value.status_code == 503


def test_handshake_with_correct_token_echoes_challenge():
    response = verify_meta_webhook("subscribe", "token", "12345", "token")
    assert response.status_code == 200
    assert response.body == b"12345"


def test_handshake_with_wrong_token_is_forbidden():
    with pytest.raises(HTTPException) as excinfo:
        verify_meta_webhook("subscribe", "wrong", "12345", "token")
    assert excinfo.value.status_code == 403


def test_payload_must_be_json():
    with pytest.raises(HTTPException) as excinfo:
        parse_payload(b"not json")
    assert excinfo.value.status_code == 400
    assert parse_payload(BODY)["object"] == "whatsapp_business_account"


def test_no_guessable_token_defaults_remain_in_the_source():
    """The committed defaults (`agripulse_wa_verify_2026` and friends) had to go."""
    config_source = (Path(__file__).resolve().parents[1] / "config.py").read_text(encoding="utf-8")
    assert "agripulse_wa_verify_2026" not in config_source
    assert "agripulse_fb_verify_2026" not in config_source
    assert "agripulse_ig_verify_2026" not in config_source


def test_promotion_requires_an_admin_token():
    main_source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    promote = main_source.split("async def promote_verified_correction", 1)[1]
    assert "x_admin_token" in promote
    assert "compare_digest" in promote
    assert "503" in promote
