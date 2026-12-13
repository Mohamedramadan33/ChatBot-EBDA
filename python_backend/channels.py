"""Multi-Channel Webhook Adapters for WhatsApp Business API, Facebook Messenger, and Web Widget.

Every POST webhook now has to prove it came from Meta: the payload signature is checked
with META_APP_SECRET before anything is parsed, and both the signature check and the GET
verification handshake fail closed when their secret is unset. Previously the POST
handlers trusted any payload, and the verification tokens had guessable defaults
committed to the repo (`agripulse_wa_verify_2026`), so anyone could post messages as a
farmer or complete the handshake.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
from fastapi import HTTPException
from fastapi.responses import PlainTextResponse

from .config import settings
from .i18n import label_title, t
from .persona import format_message_for_channel, shorten_choice_title

SIGNATURE_HEADER = "x-hub-signature-256"


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> None:
    """Validate Meta's X-Hub-Signature-256 over the raw request body. Fails closed."""
    if not app_secret:
        raise HTTPException(
            status_code=503,
            detail="META_APP_SECRET is not configured; refusing to process unverified webhook traffic.",
        )
    if not signature_header:
        raise HTTPException(status_code=403, detail="Missing x-hub-signature-256 header.")
    algorithm, _, provided = signature_header.partition("=")
    if algorithm.strip().lower() != "sha256" or not provided:
        raise HTTPException(status_code=403, detail="Unsupported webhook signature format.")
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, provided.strip()):
        raise HTTPException(status_code=403, detail="Invalid x-hub-signature-256.")


def verify_meta_webhook(
    mode: str | None,
    token: str | None,
    challenge: str | None,
    expected_token: str,
) -> PlainTextResponse:
    """Shared GET webhook verification handshake. Fails closed when no token is configured."""
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Webhook verification token is not configured; the handshake is refused.",
        )
    if mode == "subscribe" and token and challenge is not None and hmac.compare_digest(token, expected_token):
        return PlainTextResponse(content=challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Webhook verification token mismatch.")


def parse_whatsapp_inbound(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract one event per inbound WhatsApp message.

    Every event carries `kind`, which is what the webhook handler dispatches on:

    * ``text``     - typed text, a reply button or a list selection (`text` is set)
    * ``image``    - a photo, with `media_id` or inline `media_b64` plus `mime_type`,
                     and the caption in `text` when the farmer wrote one
    * ``audio``    - a voice note, same media fields, to be transcribed
    * ``location`` - a shared pin, with `latitude`, `longitude` and `location_label`

    Delivery/read receipts and unsupported message types produce no event, so a status
    callback never triggers an answer.
    """
    extracted: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if value.get("statuses") and not value.get("messages"):
                continue
            contacts = value.get("contacts", [])
            profile_name = contacts[0].get("profile", {}).get("name", "Grower") if contacts else "Grower"
            for msg in value.get("messages", []):
                sender = msg.get("from", "unknown")
                msg_type = msg.get("type", "")
                event: dict[str, Any] = {
                    "session_id": f"whatsapp:{sender}",
                    "external_user_id": sender,
                    "profile_name": profile_name,
                    "message_id": msg.get("id", ""),
                    "text": "",
                    "kind": "text",
                }
                if msg_type == "text":
                    event["text"] = msg.get("text", {}).get("body", "").strip()
                elif msg_type == "interactive":
                    inter = msg.get("interactive", {})
                    event["text"] = (
                        inter.get("button_reply", {}).get("id")
                        or inter.get("button_reply", {}).get("title")
                        or inter.get("list_reply", {}).get("id")
                        or inter.get("list_reply", {}).get("title")
                        or ""
                    ).strip()
                elif msg_type == "button":
                    button = msg.get("button", {})
                    event["text"] = (button.get("payload") or button.get("text") or "").strip()
                elif msg_type == "location":
                    location = msg.get("location", {})
                    if location.get("latitude") is None or location.get("longitude") is None:
                        continue
                    event["kind"] = "location"
                    event["latitude"] = float(location["latitude"])
                    event["longitude"] = float(location["longitude"])
                    event["location_label"] = str(
                        location.get("name") or location.get("address") or "موقع المزرعة"
                    )
                elif msg_type in ("image", "audio", "document"):
                    media = msg.get(msg_type, {}) or {}
                    mime = str(media.get("mime_type") or {"image": "image/jpeg", "audio": "audio/ogg"}.get(msg_type, ""))
                    if msg_type == "document" and not (mime.startswith("image/") or mime == "application/pdf"):
                        continue  # only PDFs and photos sent as files can be read
                    # A document (soil/water test PDF) is read like a photo: attached to the turn.
                    event["kind"] = "audio" if msg_type == "audio" else "image"
                    event["mime_type"] = mime
                    if msg_type in ("image", "document"):
                        event["text"] = (media.get("caption") or "").strip()
                    if media.get("base64"):
                        event["media_b64"] = str(media["base64"])
                    elif media.get("id"):
                        event["media_id"] = str(media["id"])
                    else:
                        continue
                else:
                    continue
                if event["kind"] == "text" and not event["text"]:
                    continue
                extracted.append(event)
    return extracted


async def dispatch_whatsapp_reply(
    recipient_phone: str,
    reply_text: str,
    choices: list[str] | None = None,
    language: str = "ar",
) -> dict[str, Any]:
    """Send outbound WhatsApp message via Meta Graph API using native Reply Buttons / Interactive List."""
    valid_choices = [c for c in (choices or []) if c][:10]
    clean_body = format_message_for_channel(reply_text, "whatsapp", bool(valid_choices), language=language)

    if not valid_choices:
        outbound_body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_phone,
            "type": "text",
            "text": {"preview_url": False, "body": clean_body},
        }
    elif len(valid_choices) <= 3:
        outbound_body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_phone,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": clean_body},
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {
                                "id": label[:256],
                                "title": shorten_choice_title(label_title(label, language), 20),
                            },
                        }
                        for label in valid_choices
                    ]
                },
            },
        }
    else:
        outbound_body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_phone,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": clean_body},
                "action": {
                    "button": t("list_button", language),
                    "sections": [
                        {
                            "title": t("list_section", language),
                            "rows": [
                                {
                                    "id": label[:200],
                                    "title": shorten_choice_title(label_title(label, language), 24),
                                    **(
                                        {"description": label_title(label, language)[:72]}
                                        if shorten_choice_title(label_title(label, language), 24)
                                        != label_title(label, language)
                                        or len(label_title(label, language)) > 24
                                        else {}
                                    ),
                                }
                                for label in valid_choices
                            ],
                        }
                    ],
                },
            },
        }

    if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
        return {"dispatched": False, "mode": "sandbox_preview", "graph_payload": outbound_body}

    url = f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, json=outbound_body, headers=headers)
        return {"dispatched": resp.is_success, "status_code": resp.status_code, "graph_payload": outbound_body}


async def dispatch_whatsapp_audio(recipient_phone: str, audio: bytes, mime_type: str = "audio/ogg") -> dict[str, Any]:
    """Send a voice note: upload the OGG/Opus file, then send it as an audio message.

    WhatsApp does not accept a link or raw bytes inline for audio, and its voice notes have
    to be OGG with the Opus codec in mono, so the file is uploaded to Meta first and the
    message references the media id that comes back.
    """
    if not audio:
        return {"dispatched": False, "mode": "no_audio"}
    if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
        return {"dispatched": False, "mode": "sandbox_preview", "bytes": len(audio)}

    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    upload_url = f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/media"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            upload = await client.post(
                upload_url,
                headers=headers,
                data={"messaging_product": "whatsapp", "type": mime_type},
                files={"file": ("answer.mp3" if "mpeg" in mime_type else "answer.ogg", audio, mime_type)},
            )
            if not upload.is_success:
                return {"dispatched": False, "stage": "upload", "status_code": upload.status_code, "body": upload.text[:300]}
            media_id = upload.json().get("id")
            if not media_id:
                return {"dispatched": False, "stage": "upload", "body": upload.text[:300]}
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_phone,
                "type": "audio",
                "audio": {"id": media_id},
            }
            sent = await client.post(
                f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages",
                json=payload,
                headers=headers,
            )
            return {"dispatched": sent.is_success, "status_code": sent.status_code, "media_id": media_id}
    except Exception as exc:  # a failed voice note must never lose the text answer
        return {"dispatched": False, "error": str(exc)[:200]}


async def dispatch_messenger_audio(
    recipient_id: str, audio: bytes, mime_type: str = "audio/ogg", access_token: str | None = None
) -> dict[str, Any]:
    """Send a voice note on Messenger (or Instagram, with its token): upload, then send the attachment id."""
    if not audio:
        return {"dispatched": False, "mode": "no_audio"}
    token = access_token if access_token is not None else settings.messenger_page_access_token
    if not token:
        return {"dispatched": False, "mode": "sandbox_preview", "bytes": len(audio)}

    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            upload = await client.post(
                "https://graph.facebook.com/v21.0/me/message_attachments",
                headers=headers,
                data={"type": "audio"},
                files={"filedata": ("answer.mp3" if "mpeg" in mime_type else "answer.ogg", audio, mime_type)},
            )
            if not upload.is_success:
                return {"dispatched": False, "stage": "upload", "status_code": upload.status_code, "body": upload.text[:300]}
            attachment_id = upload.json().get("attachment_id")
            if not attachment_id:
                return {"dispatched": False, "stage": "upload", "body": upload.text[:300]}
            payload = {
                "recipient": {"id": recipient_id},
                "messaging_type": "RESPONSE",
                "message": {"attachment": {"type": "audio", "payload": {"attachment_id": attachment_id}}},
            }
            sent = await client.post(
                "https://graph.facebook.com/v21.0/me/messages", json=payload, headers=headers
            )
            return {"dispatched": sent.is_success, "status_code": sent.status_code, "attachment_id": attachment_id}
    except Exception as exc:
        return {"dispatched": False, "error": str(exc)[:200]}


def parse_messenger_inbound(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract one event per inbound Messenger message.

    Same `kind` vocabulary as WhatsApp, except Messenger sends attachment URLs instead of
    media ids, so an image or voice note carries `media_url`.
    """
    extracted: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for event in entry.get("messaging", []):
            sender_psid = event.get("sender", {}).get("id", "unknown")
            message = event.get("message", {})
            postback = event.get("postback", {})
            if message and message.get("is_echo"):
                continue
            if not message and not postback:
                continue
            text = (
                (message.get("quick_reply") or {}).get("payload")
                or postback.get("payload")
                or message.get("text")
                or ""
            ).strip()
            message_id = message.get("mid", "")
            if not message_id and postback and event.get("timestamp"):
                message_id = f"pb:{sender_psid}:{event.get('timestamp')}"
            parsed: dict[str, Any] = {
                "session_id": f"messenger:{sender_psid}",
                "external_user_id": sender_psid,
                "profile_name": f"عضو ماسنجر ({sender_psid[-4:]})",
                "message_id": message_id,
                "text": text,
                "kind": "text",
            }
            for attachment in message.get("attachments") or []:
                attachment_type = attachment.get("type")
                payload_obj = attachment.get("payload") or {}
                if attachment_type == "image" and parsed["kind"] == "text":
                    parsed["kind"] = "image"
                    parsed["mime_type"] = str(payload_obj.get("mime_type") or "image/jpeg")
                    if payload_obj.get("base64"):
                        parsed["media_b64"] = str(payload_obj["base64"])
                    elif payload_obj.get("url"):
                        parsed["media_url"] = str(payload_obj["url"])
                elif attachment_type == "location" and parsed["kind"] == "text":
                    coordinates = payload_obj.get("coordinates") or {}
                    if coordinates.get("lat") is None or coordinates.get("lon") is None:
                        continue
                    parsed["kind"] = "location"
                    parsed["latitude"] = float(coordinates["lat"])
                    parsed["longitude"] = float(coordinates["lon"])
                    parsed["location_label"] = str(attachment.get("title") or "موقع المزرعة")
                elif attachment_type == "file" and parsed["kind"] == "text" and payload_obj.get("url"):
                    url = str(payload_obj["url"])
                    if url.split("?")[0].lower().endswith(".pdf"):
                        parsed["kind"] = "image"
                        parsed["mime_type"] = "application/pdf"
                        parsed["media_url"] = url
                elif attachment_type == "audio" and not parsed["text"] and parsed["kind"] == "text":
                    if payload_obj.get("url"):
                        parsed["kind"] = "audio"
                        parsed["media_url"] = str(payload_obj["url"])
                        parsed["mime_type"] = str(payload_obj.get("mime_type") or "audio/ogg")
            if parsed["kind"] == "text" and not parsed["text"]:
                continue
            extracted.append(parsed)
    return extracted


async def dispatch_messenger_reply(
    recipient_psid: str,
    reply_text: str,
    choices: list[str] | None = None,
    language: str = "ar",
    access_token: str | None = None,
) -> dict[str, Any]:
    """Send outbound Facebook Messenger (or Instagram, with its own token) reply via Graph API Send endpoint (plain Arabic + Quick Replies)."""
    clean_text = format_message_for_channel(reply_text, "messenger", bool(choices), language=language)
    valid_choices = [c for c in (choices or []) if c][:13]
    msg_obj: dict[str, Any] = {"text": clean_text}
    if valid_choices:
        msg_obj["quick_replies"] = [
            {
                "content_type": "text",
                "title": shorten_choice_title(label_title(label, language), 20),
                "payload": label[:1000],
            }
            for label in valid_choices
        ]

    outbound_body = {
        "recipient": {"id": recipient_psid},
        "messaging_type": "RESPONSE",
        "message": msg_obj,
    }
    token = access_token if access_token is not None else settings.messenger_page_access_token
    if not token:
        return {"dispatched": False, "mode": "sandbox_preview", "graph_payload": outbound_body}

    url = "https://graph.facebook.com/v21.0/me/messages"
    params = {"access_token": token}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, params=params, json=outbound_body)
        return {"dispatched": resp.is_success, "status_code": resp.status_code, "graph_payload": outbound_body}


def parse_payload(raw_body: bytes) -> dict[str, Any]:
    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Webhook payload is not valid JSON.") from exc
