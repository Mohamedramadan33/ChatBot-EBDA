"""EBDA advisor — one page, three channel views, one backend.

WhatsApp, Messenger and a website widget, each with its own skin, all calling the same
turn function in `python_backend`. The answer is therefore identical across the three;
only the formatting and the look differ, which is what the channel formatter is for.

With no `GEMINI_API_KEY` the advisor still works: answers are quoted from the
association's own files with their sources, and a question the files do not cover is
refused in plain Arabic instead of being answered from thin air. The banner at the top
says which mode is running.

Run it:  python app.py     then open http://localhost:7860
"""
from __future__ import annotations

import base64
import html
import io
import logging
import mimetypes
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

import inspect

import gradio as gr
import uvicorn
from fastapi import FastAPI
from PIL import Image

from python_backend import main as backend
from python_backend.config import settings
from python_backend.main import (
    VOICE_NOTE_UNREADABLE,
    rag_pipeline,
    registrations,
    run_advisor_turn,
)
from python_backend.media import transcribe_audio
from python_backend.speech import should_reply_with_voice, synthesize
from python_backend.weather_advisory import spray_and_irrigation_advisory

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("agripulse.ui")

BOOT = rag_pipeline.ingest_directory()
logger.info(
    "Ready: %s chunks from %s files.", BOOT.get("chunks_upserted"), BOOT.get("files_processed")
)

# ---------------------------------------------------------------------------
# Channel skins: same conversation, the way each app actually looks
# ---------------------------------------------------------------------------
SKINS: dict[str, dict[str, Any]] = {
    "whatsapp": {
        "channel": "whatsapp",
        "app_name": "EBDA — المستشار الزراعي",
        "app_sub": "متصل الآن · مرشد الزراعة العضوية",
        "header_bg": "linear-gradient(180deg,#075E54 0%,#128C7E 100%)",
        "chat_bg": "#ECE5DD",
        "user_bg": "#DCF8C6",
        "user_fg": "#111B21",
        "bot_bg": "#FFFFFF",
        "bot_fg": "#111B21",
        "radius": "8px 0 8px 8px",
        "bot_radius": "0 8px 8px 8px",
        "avatar": "🌿",
        "frame": "#0b141a",
        "accent": "#128C7E",
        "placeholder": "اكتب رسالتك على واتساب…",
        "empty": "ابدأ المحادثة — اسأل عن محصول أو اكتب «القائمة»",
        "hint": "واتساب · ردود مقصوصة عند 3,950 حرف وتنسيق *عريض*",
    },
    "messenger": {
        "channel": "messenger",
        "app_name": "EBDA Organic",
        "app_sub": "Facebook Messenger · عادةً يرد خلال دقائق",
        "header_bg": "linear-gradient(135deg,#0084FF 0%,#A033FF 100%)",
        "chat_bg": "#F0F2F5",
        "user_bg": "#0084FF",
        "user_fg": "#FFFFFF",
        "bot_bg": "#FFFFFF",
        "bot_fg": "#050505",
        "radius": "18px 18px 4px 18px",
        "bot_radius": "18px 18px 18px 4px",
        "avatar": "🌱",
        "frame": "#1c1e21",
        "accent": "#0084FF",
        "placeholder": "Aa اكتب رسالة…",
        "empty": "مرحباً! اسأل عن أي محصول أو مشكلة في أرضك",
        "hint": "ماسنجر · نص عادي بعناوين ▪ ونقاط • بدون نجوم",
    },
    "widget": {
        "channel": "widget",
        "app_name": "مساعد الجمعية الزراعي",
        "app_sub": "الموقع الإلكتروني · Economy of Love",
        "header_bg": "linear-gradient(135deg,#0f766e 0%,#115e59 100%)",
        "chat_bg": "#F8FAFC",
        "user_bg": "#0f766e",
        "user_fg": "#FFFFFF",
        "bot_bg": "#FFFFFF",
        "bot_fg": "#0f172a",
        "radius": "14px 14px 14px 4px",
        "bot_radius": "14px 14px 14px 4px",
        "avatar": "🌾",
        "frame": "#e2e8f0",
        "accent": "#0f766e",
        "placeholder": "اسأل عن محصول، ري، تسميد، أو أرسل صورة نبات…",
        "empty": "أهلاً بك — كيف نساعدك في أرضك اليوم؟",
        "hint": "الموقع · إجابة منظمة بعناوين ونقاط بمعدلات الفدان",
    },
}

ORDER = ["whatsapp", "messenger", "widget"]


def _rich(text: str) -> str:
    """Escape, then apply the little formatting the answer layer emits."""
    safe = html.escape(text or "")
    safe = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", safe, flags=re.MULTILINE)
    safe = re.sub(r"^\s*[-*]\s+", "• ", safe, flags=re.MULTILINE)
    safe = re.sub(r"(https?://[^\s<]+)", r'<a href="\1" target="_blank" style="color:inherit">\1</a>', safe)
    return safe.replace("\n", "<br>")


def render_chat(skin_key: str, messages: list[dict[str, str]] | None) -> str:
    skin = SKINS[skin_key]
    messages = messages or []
    rows: list[str] = []

    if not messages:
        empty = html.escape(str(skin["empty"]))
        rows.append(
            '<div style="text-align:center;color:#6b7280;font-size:12px;padding:26px 12px;'
            'line-height:1.7">' + empty + "</div>"
        )

    for message in messages:
        mine = message.get("role") == "user"
        bg = skin["user_bg"] if mine else skin["bot_bg"]
        fg = skin["user_fg"] if mine else skin["bot_fg"]
        radius = skin["radius"] if mine else skin["bot_radius"]
        side = "flex-end" if mine else "flex-start"
        avatar = ""
        if not mine:
            avatar = (
                '<div style="width:24px;height:24px;border-radius:50%;background:#fff;'
                "display:flex;align-items:center;justify-content:center;font-size:13px;"
                'margin-inline-end:6px;box-shadow:0 1px 2px rgba(0,0,0,.15)">'
                + str(skin["avatar"])
                + "</div>"
            )
        bubble = (
            '<div style="max-width:84%%;background:%s;color:%s;padding:9px 12px;border-radius:%s;'
            'font-size:13px;line-height:1.65;direction:rtl;text-align:right;'
            'box-shadow:0 1px 1px rgba(0,0,0,.10);word-break:break-word">%s</div>'
            % (bg, fg, radius, _rich(str(message.get("content", ""))))
        )
        rows.append(
            '<div style="display:flex;justify-content:%s;align-items:flex-end;margin:7px 0">%s%s</div>'
            % (side, avatar, bubble)
        )

    body = "".join(rows)
    is_phone = skin_key in ("whatsapp", "messenger")
    if is_phone:
        frame_style = (
            "border:8px solid %s;border-radius:26px;overflow:hidden;"
            "box-shadow:0 12px 28px rgba(15,23,42,.18);background:%s"
            % (skin["frame"], skin["chat_bg"])
        )
    else:
        frame_style = (
            "border:1px solid %s;border-radius:16px;overflow:hidden;"
            "box-shadow:0 10px 24px rgba(15,23,42,.12);background:%s"
            % (skin["frame"], skin["chat_bg"])
        )

    header = (
        '<div style="background:%s;color:#fff;padding:11px 14px;display:flex;align-items:center;gap:10px">'
        '<div style="width:34px;height:34px;border-radius:50%%;background:rgba(255,255,255,.22);'
        'display:flex;align-items:center;justify-content:center;font-size:17px">%s</div>'
        '<div style="line-height:1.25"><div style="font-weight:700;font-size:14px">%s</div>'
        '<div style="font-size:11px;opacity:.85">%s</div></div></div>'
        % (
            skin["header_bg"],
            str(skin["avatar"]),
            html.escape(str(skin["app_name"])),
            html.escape(str(skin["app_sub"])),
        )
    )
    hint = (
        '<div style="background:#ffffff;border-top:1px solid rgba(0,0,0,.06);padding:6px 12px;'
        'font-size:10.5px;color:#64748b;direction:rtl;text-align:right">%s</div>'
        % html.escape(str(skin["hint"]))
    )
    return (
        '<div style="%s;direction:rtl">%s'
        '<div style="height:430px;overflow-y:auto;padding:10px 12px 14px">%s</div>%s</div>'
        % (frame_style, header, body, hint)
    )


def _image_payload(image_path: str | None) -> tuple[str | None, str]:
    """Read an uploaded image as base64, converting anything unusual to JPEG."""
    if not image_path:
        return None, "image/jpeg"
    path = Path(image_path)
    if not path.exists():
        return None, "image/jpeg"
    raw = path.read_bytes()
    mime, _ = mimetypes.guess_type(str(path))
    if mime in ("image/jpeg", "image/png", "image/webp", "application/pdf"):
        return base64.b64encode(raw).decode("ascii"), mime
    with Image.open(path) as image:
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=88)
        return base64.b64encode(buffer.getvalue()).decode("ascii"), "image/jpeg"


async def _voice_file(answer: str, language: str) -> str | None:
    """The answer as an MP3 file for the audio player, or None when speech is unavailable."""
    audio, _ = await synthesize(answer, language)
    if not audio:
        return None
    handle = tempfile.NamedTemporaryFile(prefix="ebda_reply_", suffix=".mp3", delete=False)
    handle.write(audio)
    handle.close()
    return handle.name


async def send_turn(
    skin_key: str,
    text: str,
    image_path: str | None,
    history: list[dict[str, str]] | None,
    session_id: str,
    speak: bool = False,
    file_path: str | None = None,
    voice_note: bool = False,
):
    skin = SKINS[skin_key]
    history = list(history or [])
    text = (text or "").strip()
    image_b64, image_mime = _image_payload(image_path or file_path)
    if not text and not image_b64:
        return render_chat(skin_key, history), history, "", session_id, None

    # present_options=False: the farmer types (or speaks) and gets an answer. No menus,
    # no choice buttons - the guided flow still runs on the messaging channels.
    turn = await run_advisor_turn(
        session_id=session_id,
        user_message=text,
        channel=str(skin["channel"]),
        external_user_id="demo-visitor",
        image_base64=image_b64,
        image_mime=image_mime,
        present_options=False,
    )
    attachment_note = "📄 ملف مرفق" if image_mime == "application/pdf" else "📷 صورة نبات مرفقة"
    shown = ("🎤 " + text) if voice_note else text
    history.append({"role": "user", "content": shown or attachment_note})
    answer = str(turn.get("answer") or "")
    history.append({"role": "assistant", "content": answer})
    voice_path = await _voice_file(str(turn.get("spoken_text") or answer), turn.get("language", "ar")) if should_reply_with_voice(bool(speak)) else None
    return render_chat(skin_key, history), history, "", session_id, voice_path


async def send_voice(
    skin_key: str,
    audio_path: str | None,
    history: list[dict[str, str]] | None,
    session_id: str,
):
    """A recorded voice note is transcribed, then answered exactly like typed text."""
    skin = SKINS[skin_key]
    history = list(history or [])
    if not audio_path:
        return render_chat(skin_key, history), history, "", session_id, None
    raw = Path(str(audio_path)).read_bytes()
    mime, _ = mimetypes.guess_type(str(audio_path))
    transcript = await transcribe_audio(raw, mime or "audio/wav")
    if not transcript:
        history.append({"role": "user", "content": "🎤 رسالة صوتية"})
        history.append({"role": "assistant", "content": VOICE_NOTE_UNREADABLE["ar"]})
        return render_chat(skin_key, history), history, "", session_id, None
    # A voice note is answered with voice too (VOICE_REPLIES=auto).
    return await send_turn(skin_key, transcript, None, history, session_id, speak=True, voice_note=True)


async def send_location(
    skin_key: str,
    latitude: float | None,
    longitude: float | None,
    label: str,
    history: list[dict[str, str]] | None,
):
    skin = SKINS[skin_key]
    history = list(history or [])
    if latitude is None or longitude is None:
        return render_chat(skin_key, history), history
    answer = await spray_and_irrigation_advisory(
        float(latitude), float(longitude), label or "موقع مزرعتي", str(skin["channel"])
    )
    history.append(
        {
            "role": "user",
            "content": "📍 موقع مزرعتي: %s (%.3f, %.3f)" % (label or "", float(latitude), float(longitude)),
        }
    )
    history.append({"role": "assistant", "content": answer})
    return render_chat(skin_key, history), history


def reset_chat(skin_key: str):
    return (
        render_chat(skin_key, []),
        [],
        "",
        "demo:%s:%s" % (skin_key, uuid.uuid4().hex[:8]),
        None,
    )


def mode_banner() -> str:
    if settings.has_gemini():
        return (
            '<div style="background:#ecfdf5;border:1px solid #a7f3d0;color:#065f46;'
            'border-radius:12px;padding:10px 14px;font-size:13px;direction:rtl;text-align:right">'
            "✅ <b>مفتاح Gemini مُهيّأ</b> — الردود مولّدة من أدلة الجمعية، والمصادر بتتسجل في اللوج مش في الرد."
            "</div>"
        )
    return (
        '<div style="background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;'
        'border-radius:12px;padding:10px 14px;font-size:13px;direction:rtl;text-align:right">'
        "ℹ️ <b>بدون مفتاح Gemini</b> — الردود مقتبسة من أدلة الجمعية نفسها، "
        "والسؤال اللي مش عندنا بيُرفض بوضوح بدل ما يتألف. الإجابة بتتحسن لو اتضاف مفتاح."
        "</div>"
    )


def build_view(skin_key: str) -> None:
    skin = SKINS[skin_key]
    skin_state = gr.State(value=skin_key)
    session = gr.State(value="demo:%s:%s" % (skin_key, uuid.uuid4().hex[:8]))
    history = gr.State(value=[])
    chat = gr.HTML(value=render_chat(skin_key, []))
    with gr.Row():
        box = gr.Textbox(
            show_label=False,
            placeholder=str(skin["placeholder"]),
            lines=1,
            max_lines=4,
            scale=5,
            container=False,
        )
        send = gr.Button("إرسال", variant="primary", scale=1, min_width=80)
    with gr.Row():
        voice = gr.Audio(
            label="🎤 أو سجّل سؤالك بصوتك",
            sources=["microphone"],
            type="filepath",
            scale=4,
        )
        voice_send = gr.Button("🎤 فرّغ الصوت وابعت", size="sm", scale=1)
    reply_audio = gr.Audio(label="🔊 الرد بالصوت", type="filepath", interactive=False, autoplay=True)
    speak = gr.Checkbox(value=False, label="🔊 رد بالصوت على الأسئلة المكتوبة كمان")
    with gr.Accordion("📷 صورة نبات · 📍 موقع المزرعة", open=False):
        image = gr.Image(
            label="ارفع صورة ورقة أو آفة (تشخيص عضوي)",
            type="filepath",
            sources=["upload", "webcam"],
            height=150,
        )
        document = gr.File(
            label="📄 أو ارفع تحليل تربة / مياه (PDF)",
            file_types=[".pdf"],
            type="filepath",
        )
        with gr.Row():
            latitude = gr.Number(value=30.6667, label="خط العرض", scale=1)
            longitude = gr.Number(value=30.0667, label="خط الطول", scale=1)
        location_label = gr.Textbox(value="النوبارية - البحيرة", label="اسم المنطقة", lines=1)
        location_button = gr.Button("🌤️ طقس المزرعة وتوقيت الرش", size="sm")
    reset = gr.Button("🔄 محادثة جديدة", size="sm")

    outputs = [chat, history, box, session, reply_audio]
    send.click(send_turn, inputs=[skin_state, box, image, history, session, speak, document], outputs=outputs)
    box.submit(send_turn, inputs=[skin_state, box, image, history, session, speak, document], outputs=outputs)
    voice_send.click(send_voice, inputs=[skin_state, voice, history, session], outputs=outputs)
    location_button.click(
        send_location,
        inputs=[skin_state, latitude, longitude, location_label, history],
        outputs=[chat, history],
    )
    reset.click(reset_chat, inputs=[skin_state], outputs=outputs)


CSS = """
/* Direction belongs to the words: Arabic reads right to left, English and German left to
   right, and a Latin product name or a figure inside an Arabic line keeps its own order. */
#chatbot{direction:rtl;}
#chatbot .message .md,#chatbot .message .message-content,#chatbot .message p,
#chatbot .message li,#chatbot .message h1,#chatbot .message h2,#chatbot .message h3,
#chatbot .message blockquote{
  unicode-bidi:plaintext !important;text-align:start !important;}
#chatbot .message .md,#chatbot .message .message-content{direction:rtl;}
#chatbot .message strong,#chatbot .message b{unicode-bidi:isolate !important;}
#ask textarea{direction:rtl;text-align:right;}
#chatbot .placeholder{unicode-bidi:plaintext;text-align:center;}

/* The app is one fixed look: light, on every device, whatever the system prefers. */
:root,html,body,.gradio-container{color-scheme:light !important;}
html.dark,html[data-theme="dark"]{color-scheme:light !important;}

/* Gradio flips its own variables in dark mode; pin the ones the chat uses. */
.gradio-container,html.dark .gradio-container,html[data-theme="dark"] .gradio-container{
  --body-text-color:#16241c !important;
  --body-text-color-subdued:#4b5b52 !important;
  --background-fill-primary:#ffffff !important;
  --background-fill-secondary:#f7fbf8 !important;
  --block-background-fill:#ffffff !important;
  --block-label-text-color:#14512f !important;
  --block-title-text-color:#14512f !important;
  --border-color-primary:#dce7df !important;
  --input-background-fill:#ffffff !important;
  --neutral-50:#ffffff !important; --neutral-100:#f7fbf8 !important;
  --neutral-200:#eef3ef !important; --neutral-300:#dce7df !important;
  --neutral-800:#16241c !important; --neutral-900:#14512f !important; --neutral-950:#0f3d24 !important;
}

/* The two bubbles: dark text on the light fills, in both themes. */
#chatbot .message-row .message,html.dark #chatbot .message-row .message{color:#16241c !important;}
#chatbot .message-row.bot-row,html.dark #chatbot .message-row.bot-row{background:#f7fbf8 !important;border-color:#e3ede7 !important;}
#chatbot .message-row.user-row,html.dark #chatbot .message-row.user-row{background:#e8f3ec !important;border-color:#d6e8dc !important;}
#chatbot .message-row.user-row .message,#chatbot .message-row.bot-row .message{background:transparent !important;color:#16241c !important;}
#chatbot .message strong,#chatbot .message b{color:#14512f !important;}
#chatbot .message a{color:#14512f !important;text-decoration:underline;}
#chatbot .message code{background:#eef3ef !important;color:#16241c !important;}
#chatbot .placeholder,#chatbot .message-row .message p{color:inherit !important;}
#note,html.dark #note{background:#fff4d6 !important;color:#7a5a00 !important;border-color:#f0dfae !important;}
#lang label[data-testid$="-radio-label"]{background:#ffffff !important;color:#16241c !important;}
#ask textarea{background:#ffffff !important;color:#16241c !important;}
body,html{background:#ffffff !important;}
footer,footer a{color:#4b5b52 !important;}
/* A phone screen: the bubbles keep their padding and never run edge to edge. */
@media (max-width:420px){
  .gradio-container{padding-left:6px !important;padding-right:6px !important;}
  /* The avatar and the copy buttons took the width the words needed. */
  #chatbot .message-row{width:100% !important;max-width:100% !important;padding:8px 8px !important;
    display:block !important;margin-left:0 !important;margin-right:0 !important;}
  #chatbot .avatar-container{display:none !important;}
  #chatbot .message-buttons{display:none !important;}
  /* The chat's floating toolbar would sit on the first line of a full-width bubble. */
  #chatbot .icon-button-wrapper{display:none !important;}
  #chatbot .message-row .flex-wrap{width:100% !important;max-width:100% !important;display:block !important;}
  #chatbot .message-row .message,
  #chatbot .message-row .message .message{font-size:14px !important;line-height:1.65 !important;
    width:100% !important;max-width:100% !important;padding:9px 11px !important;}
}

    .gradio-container { max-width: 1680px !important; }
    .ebda-col { min-width: 0 !important; }
    footer { display: none !important; }
"""
THEME = gr.themes.Soft(primary_hue="teal")


def build_ui() -> gr.Blocks:
    with gr.Blocks(
        title="EBDA — المستشار الزراعي الذكي",
        js='() => {\n  const root = document.documentElement;\n  root.classList.remove("dark");\n  root.classList.add("light");\n  root.setAttribute("data-theme", "light");\n  root.style.colorScheme = "light";\n  document.body && (document.body.style.colorScheme = "light");\n  return [];\n}',
        head="<meta name=\"color-scheme\" content=\"light\">",
    ) as demo:
        gr.HTML(
            '<div style="direction:rtl;text-align:right;padding:6px 2px 2px">'
            '<div style="font-size:23px;font-weight:800;color:#0f172a">'
            "🌿 المستشار الزراعي الذكي — الجمعية المصرية للزراعة الحيوية (EBDA)</div>"
            '<div style="font-size:13px;color:#475569;margin-top:4px">'
            "نفس المحرك في كل قناة: واتساب، ماسنجر، والموقع. اسأل بحرية عن محصول، ري، تسميد، مكافحة، "
            "أو ارفع صورة ورقة نبات، أو سجّل سؤالك بصوتك — والإجابة دايمًا من الجمعية.</div></div>"
        )
        gr.HTML(mode_banner())
        with gr.Row(equal_height=False):
            for skin_key in ORDER:
                with gr.Column(elem_classes="ebda-col", scale=1):
                    build_view(skin_key)
        with gr.Accordion("📋 المزارعون المسجلون (تدفق التسجيل في نفس المحرك)", open=False):
            table = gr.Dataframe(
                headers=[
                    "رقم العضوية",
                    "الاسم",
                    "التليفون",
                    "المحافظة",
                    "المساحة والري",
                    "المحاصيل",
                    "الدعم",
                ],
                interactive=False,
            )
            refresh = gr.Button("تحديث", size="sm")

            def _rows() -> list[list[str]]:
                return [
                    [
                        str(row.get("registration_id", "")),
                        str(row.get("full_name", "")),
                        str(row.get("phone", "")),
                        str(row.get("governorate", "")),
                        str(row.get("land_and_irrigation", "")),
                        str(row.get("crops", "")),
                        str(row.get("support_needed", "")),
                    ]
                    for row in registrations.list_confirmed()
                ]

            refresh.click(_rows, outputs=[table])
    return demo


demo = build_ui()
app = FastAPI(title="EBDA advisor")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "chunks": BOOT.get("chunks_upserted"),
        "files": BOOT.get("files_processed"),
        "gemini_configured": settings.has_gemini(),
        "generation_model": settings.generation_model,
        "generation_error": backend.GENERATION_ERROR,
        "retrieval": rag_pipeline.status(),
    }


_mount_kwargs: dict[str, Any] = {}
_mount_params = inspect.signature(gr.mount_gradio_app).parameters
if "css" in _mount_params:
    _mount_kwargs["css"] = CSS
if "theme" in _mount_params:
    _mount_kwargs["theme"] = THEME

app = gr.mount_gradio_app(app, demo, path="/", **_mount_kwargs)

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or os.environ.get("GRADIO_SERVER_PORT") or "7860")
    uvicorn.run(app, host="0.0.0.0", port=port)
