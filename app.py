"""The advisor as a Gradio app for a free-plan Hugging Face Space, in Arabic, English and German.

Free personal accounts can only run Gradio Spaces (Docker Spaces need a paid plan), so
this is the same advisor core behind a Gradio chat: same retrieval, same citations, same
rate limits, same honesty when the corpus has no answer.

The corpus is the association's own material and sits in this Space's own data folder.
This Space is private, so the documents are never published.
"""
from __future__ import annotations

import asyncio
import datetime
import html
import json
import logging
import os
import re
import sys
import tempfile
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gradio as gr
import httpx

# This Space runs on ZeroGPU hardware, which refuses to start unless the app declares at
# least one GPU function. Nothing here needs a GPU: the model calls go to Gemini over
# HTTP, so the probe is never called and never takes a GPU slice.
try:
    import spaces  # shipped by the ZeroGPU runtime

    @spaces.GPU
    def _zerogpu_probe() -> str:
        return ""
except ImportError:  # a plain CPU container, where the check does not exist
    pass

from python_backend.answers import busy_reply, youtube_cards
from python_backend.suggestions import build_suggestions
from python_backend.corpus_sync import sync as sync_corpus
from python_backend.i18n import DEMO_LABEL, label_enabled
from python_backend.rate_limit import key_for, limiter
from python_backend.main import rag_pipeline, run_advisor_turn
from python_backend.answer_format import strip_arabic_outside_brackets
from python_backend.tts import speak_wav, tts_catalogue

# The corpus is not in this repository: it is pulled from the private dataset at startup.
CORPUS = sync_corpus()
BOOT = rag_pipeline.ingest_directory()
CHUNKS = BOOT.get("chunks_upserted", 0)
try:
    print("Corpus sync: " + json.dumps(CORPUS, ensure_ascii=False), flush=True)
    print(
        "Corpus: " + json.dumps(
            {
                "chunks": CHUNKS,
                "dropped_banned": BOOT.get("chunks_dropped_banned"),
                "by_source": rag_pipeline.store.stats()["by_source"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
except Exception as exc:  # noqa: BLE001 - a log line must never stop the app
    print(f"Corpus: stats failed {exc}", flush=True)

ASSETS = ROOT / "assets"

# Where the answer came from is internal: the farmer reads the advice, and the dashboard
# and the runtime log keep the trace. Nothing here reaches the chat.
LOG = logging.getLogger("ebda.answers")
LOG.setLevel(logging.INFO)
TRACE_PATH = Path(os.environ.get("SOURCE_TRACE_PATH", ".local_store/source_trace.jsonl"))


def log_sources(session_id: str, question: str, lang: str, hits: list[dict]) -> None:
    """Record what answered this turn, for the association rather than for the farmer."""
    try:
        record = {
            "session_id": session_id,
            "language": lang,
            "question": question,
            "sources": [
                {
                    "crop": (hit.get("crop") or "").strip(),
                    "axis": (hit.get("axis_label") or "").strip(),
                    "source": (hit.get("source") or "").strip(),
                    "doc_kind": (hit.get("doc_kind") or "").strip(),
                    "video_title": (hit.get("video_title") or "").strip(),
                }
                for hit in (hits or [])
            ][:6],
        }
        # print, not logging: the Space runtime log keeps what the app prints
        print("answer_trace " + json.dumps(record, ensure_ascii=False), flush=True)
        TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with TRACE_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - logging must never break an answer
        LOG.warning("answer_trace failed: %s", exc)

ARABIC = re.compile(r"[\u0600-\u06FF]")
GERMAN_HINTS = {
    "der", "die", "das", "und", "wie", "was", "für", "ist", "ich", "kann", "mein",
    "mit", "von", "nicht", "bei", "oder", "eine", "einen", "dem", "den", "zu", "im",
    "auf", "welche", "wann", "soll", "muss", "brauche", "bekämpfen", "düngen",
    # A short question like "Welche Zwiebelsorten gibt es?" is German and nothing else;
    # counting only the function words used to read it as English and answer in English.
    "gibt", "es", "warum", "welcher", "welches", "sorten", "sorte", "anbau", "ernte",
    "lagern", "lagerung", "pflanzen", "pflanze", "säen", "saatgut", "unkraut", "schädlinge",
    "krankheit", "bewässern", "bewässerung", "düngung", "boden", "ziele", "sind", "wird",
    "werden", "haben", "hat", "sie", "wir", "man", "auch", "noch", "mehr", "viel", "wenn",
}
ENGLISH_HINTS = {
    "the", "is", "are", "do", "does", "how", "when", "what", "which", "why", "i", "my",
    "for", "of", "to", "and", "with", "can", "should", "much", "many", "need", "plant",
    "store", "harvest", "soil", "water", "seeds", "varieties", "fertiliser", "fertilizer",
}

TEXT = {
    "ar": {
        "title": "مرشد الزراعة العضوية",
        "note": (
            "مرشد الزراعة العضوية للجمعية المصرية للزراعة الحيوية. "
            "ولو سؤال مش عندنا، الرد هيقولك إنه مش لاقيه بدل ما يخمّن."
        ),
        "placeholder": "اكتب سؤالك الزراعي هنا...",
        "send": "إرسال",
        "empty": "اسأل سؤالاً وستجد الإجابة هنا",
        "rate": "استنى شوية 🙏 أنا برد على ناس كتير في نفس الوقت. جرّب تاني بعد دقيقة.",
        "daily": "وصلت لحد الرسايل اليومي بتاعي معاك. جرّب تاني بكرة، أو ابعت سؤال واحد مجمّع.",
        "listen": "🔊 اسمع",
        "playing": "⏹ بيتكلم",
        "bad": "👎 الإجابة غلط",
        "bad_done": "🙏 اتسجل، شكراً",
        "bad_failed": "مش عارف أسجلها دلوقتي، جرّب تاني",
    },
    "en": {
        "note": (
            "The organic farming advisor of the Egyptian Biodynamic Association. "
            "When a question is not covered, the answer says so instead of guessing."
        ),
        "placeholder": "Type your farming question here...",
        "send": "Send",
        "empty": "Ask a question and the answer will appear here",
        "rate": "One moment 🙏 I'm answering several people at once. Try again in a minute.",
        "daily": "You've reached today's message limit with me. Try again tomorrow, or send one combined question.",
        "listen": "🔊 Listen",
        "playing": "⏹ Speaking",
        "bad": "👎 Wrong answer",
        "bad_done": "🙏 Noted, thank you",
        "bad_failed": "Could not record that just now, try again",
    },
    "de": {
        "note": (
            "Der Bio-Berater der Ägyptischen Biodynamischen Vereinigung. "
            "Wenn eine Frage nicht abgedeckt ist, sagt die Antwort das, statt zu raten."
        ),
        "placeholder": "Schreib deine Anbaufrage hier...",
        "send": "Senden",
        "empty": "Stell eine Frage, dann erscheint die Antwort hier",
        "rate": "Einen Moment 🙏 Ich antworte gerade mehreren Leuten. Versuch es in einer Minute wieder.",
        "daily": "Du hast das heutige Nachrichtenlimit erreicht. Versuch es morgen wieder oder schick eine gebündelte Frage.",
        "listen": "🔊 Anhören",
        "playing": "⏹ Spricht",
        "bad": "👎 Antwort falsch",
        "bad_done": "🙏 Notiert, danke",
        "bad_failed": "Konnte ich gerade nicht speichern, versuch es noch einmal",
    },
}

AXIS = {
    "ar": {},
    "en": {
        "عام": "General", "التسميد": "Fertilizing", "المكافحة": "Pest control",
        "الري": "Irrigation", "البيئة": "Environment", "البذور": "Seeds",
        "الحصاد": "Harvest", "بعد الحصاد": "Post-harvest", "الأسئلة الشائعة": "FAQ",
    },
    "de": {
        "عام": "Allgemein", "التسميد": "Düngung", "المكافحة": "Pflanzenschutz",
        "الري": "Bewässerung", "البيئة": "Umfeld", "البذور": "Saatgut",
        "الحصاد": "Ernte", "بعد الحصاد": "Nachernte", "الأسئلة الشائعة": "FAQ",
    },
}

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

.gradio-container{max-width:880px !important;margin:0 auto !important;}
#hdr{background:linear-gradient(135deg,#1f6f43,#14512f);color:#fff;border-radius:16px;
     padding:15px 17px;display:flex;gap:13px;align-items:center;margin-bottom:10px;
     box-shadow:0 6px 18px rgba(20,60,40,.18);}
#hdr .mark{width:46px;height:46px;border-radius:13px;background:rgba(255,255,255,.16);
     display:grid;place-items:center;flex:0 0 auto;animation:float 4s ease-in-out infinite;}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
#hdr h1{margin:0;font-size:18px;font-weight:700;line-height:1.25;color:#ffffff !important;}
#hdr p{margin:4px 0 0;font-size:12px;opacity:.9;color:#ffffff !important;}
#note{background:#fff4d6;color:#7a5a00;border:1px solid #f0dfae;border-radius:12px;
      padding:9px 13px;font-size:12.5px;line-height:1.65;}
#sendbtn{min-width:52px !important;max-width:52px !important;height:46px !important;
      align-self:end;border-radius:13px !important;transition:transform .12s ease;
      background:linear-gradient(135deg,#1f6f43,#14512f) !important;border:0 !important;
      display:grid !important;place-items:center;}
#sendbtn:hover{transform:translateY(-1px);}
.starter{transition:transform .12s ease, box-shadow .12s ease;}
.starter:hover{transform:translateY(-1px);}
button.starter{background:#eef6f1 !important;border:1px solid #cfe3d7 !important;color:#14512f !important;
  border-radius:999px !important;font-size:12.5px !important;font-weight:600 !important;
  box-shadow:0 1px 2px rgba(20,60,40,.05) !important;}
button.starter{width:100% !important;flex:1 1 100% !important;text-align:center;}
button.starter:hover{background:#e2f0e8 !important;border-color:#a9cdb8 !important;}
@keyframes fadeUp{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}
#chatbot .message-row{animation:fadeUp .3s ease-out both;padding:10px 12px !important;
      border-radius:14px !important;margin:6px 0 !important;}
#chatbot .message-row.bot-row{background:#f7fbf8;border:1px solid #e3ede7;}
#chatbot .message-row.user-row{background:#e8f3ec;border:1px solid #d6e8dc;}
#chatbot .message-row .message{background:transparent !important;box-shadow:none !important;}
#chatbot{border-radius:16px !important;box-shadow:inset 0 0 0 1px #e6eee8;}
footer{opacity:.55;font-size:11px;}

/* --- the rest of the surface, so it reads as one product --- */
#chatbot .message-buttons{opacity:0;transition:opacity .18s ease;}
#chatbot .message-row:hover .message-buttons{opacity:1;}
#chatbot .message-buttons .icon-button{background:#ffffff !important;border:1px solid #dce7df !important;
  border-radius:9px !important;box-shadow:0 1px 2px rgba(20,60,40,.08) !important;}
#chatbot .message-buttons .icon-button:hover{background:#e8f3ec !important;border-color:#bfdcc9 !important;}

footer[aria-label="Gradio footer navigation"]{margin-top:14px;padding-top:10px;
  border-top:1px solid #e6eee8;justify-content:center;gap:16px;font-size:11px;opacity:.5;}
footer[aria-label="Gradio footer navigation"] a{color:#14512f !important;text-decoration:none !important;}

#lang label[data-testid$="-radio-label"]{border:1px solid #dce7df !important;border-radius:999px !important;
  padding:7px 15px !important;background:#ffffff !important;transition:transform .15s ease, box-shadow .15s ease;
  font-family:inherit !important;color:#16241c !important;}
#lang label[data-testid$="-radio-label"]:hover{border-color:#9fc7ae !important;transform:translateY(-1px);}
#lang label[data-testid$="-radio-label"].selected{background:#1f6f43 !important;border-color:#1f6f43 !important;
  color:#ffffff !important;box-shadow:0 4px 12px rgba(20,60,40,.2);}
#lang label[data-testid$="-radio-label"].selected span{color:#ffffff !important;}
#lang label[data-testid$="-radio-label"] input{position:absolute !important;opacity:0 !important;
  width:0 !important;height:0 !important;}

#ask label.show_textbox_border{border-radius:14px !important;border:1px solid #dce7df !important;
  background:#ffffff !important;box-shadow:0 1px 3px rgba(20,60,40,.05);
  transition:border-color .15s ease, box-shadow .15s ease;}
#ask label.show_textbox_border:focus-within{border-color:#1f6f43 !important;
  box-shadow:0 0 0 3px rgba(31,111,67,.13) !important;}
#ask textarea{font-family:inherit !important;font-size:15px !important;color:#16241c !important;}

.gradio-container button, .gradio-container input, .gradio-container textarea{
  font-family:"Segoe UI",Tahoma,"Noto Naskh Arabic",system-ui,sans-serif !important;}

/* The two buttons that belong to one answer. */
.ebda-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;padding-top:8px;
  border-top:1px dashed #dce7df;}
.ebda-btn{font-family:inherit !important;font-size:12.5px !important;font-weight:600 !important;
  background:#ffffff !important;color:#14512f !important;border:1px solid #cfe3d7 !important;
  border-radius:999px !important;padding:5px 13px !important;cursor:pointer;
  line-height:1.5 !important;box-shadow:0 1px 2px rgba(20,60,40,.06) !important;}
.ebda-btn:hover{background:#eef6f1 !important;border-color:#a9cdb8 !important;}
.ebda-btn[disabled]{opacity:.65 !important;cursor:default !important;}
@media (max-width:420px){.ebda-btn{font-size:12px !important;padding:5px 11px !important;}}
.ebda-suggestions{display:flex;flex-direction:column;gap:6px;margin-top:9px;padding-top:8px;
  border-top:1px dashed #e6eee8;}
.ebda-sug-title{font-size:12px;color:#4b5b52;font-weight:600;}
.ebda-sug{font-family:inherit !important;font-size:12.5px !important;text-align:start;
  background:#f7fbf8 !important;color:#14512f !important;border:1px solid #dce7df !important;
  border-radius:10px !important;padding:7px 11px !important;cursor:pointer;line-height:1.5 !important;}
.ebda-sug:hover{background:#eef6f1 !important;border-color:#a9cdb8 !important;}

.progress-text{font-family:inherit !important;color:#14512f !important;font-size:12px !important;}
.eta-bar{background:linear-gradient(90deg,#1f6f43,#5aa87c) !important;height:3px !important;border-radius:3px !important;}
"""

HEADER = f"""
<div id="hdr">
  <div class="mark">{(ASSETS / 'leaf.svg').read_text(encoding='utf-8')}</div>
  <div>
    <h1>مرشد الزراعة العضوية · Organic farming advisor · Bio-Berater</h1>
    <p>عربي · English · Deutsch &nbsp;|&nbsp; الجمعية المصرية للزراعة الحيوية · Egyptian Biodynamic Association</p>
  </div>
</div>
"""

STARTERS = [
    ("ar", "أفضل سماد عضوي للبصل؟"),
    ("en", "Best organic fertilizer for onions?"),
    ("de", "Bester organischer Dünger für Zwiebeln?"),
]


def detect_language(text: str) -> str:
    if ARABIC.search(text or ""):
        return "ar"
    low = (text or "").lower()
    if re.search(r"[äöüß]", low):
        return "de"
    words = re.findall(r"[a-zäöüß]+", low)
    german = sum(1 for w in words if w in GERMAN_HINTS)
    english = sum(1 for w in words if w in ENGLISH_HINTS)
    if german > english and german >= 1:
        return "de"
    if german >= 2 and german == english:
        return "de"
    return "en"


def limit_message(reason: str, lang: str) -> str:
    if reason == "per_day" or reason == "global_day":
        return TEXT[lang]["daily"]
    return TEXT[lang]["rate"]


async def respond(message: str, history: list, session_id: str):
    """Answer one typed question, showing the question and a working line before the
    answer exists. A turn can take seconds; without the first yield the page just sits
    there and the farmer cannot tell a slow answer from a dead one."""
    history = list(history or [])
    text = (message or "").strip()
    if not text:
        yield list(history), ""
        return

    lang = detect_language(text)
    limit_key = key_for("gradio", session_id)
    if not limiter.allow(limit_key):
        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": limit_message("per_minute", lang)})
        yield list(history), ""
        return

    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": WORKING_LINE[lang]})
    yield list(history), ""

    try:
        # A model call that never returns used to hold the page open until the Space fell
        # over. Past this cap the turn answers with the busy line instead.
        turn = await asyncio.wait_for(
            run_advisor_turn(
                session_id=session_id,
                user_message=text,
                channel="web",
                external_user_id=session_id,
            ),
            timeout=TURN_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        print(f"turn timed out after {TURN_TIMEOUT_SECONDS}s", flush=True)
        history[-1] = {"role": "assistant", "content": busy_reply(lang)}
        yield list(history), ""
        return
    answer = (turn.get("answer") or "").strip()

    # the core appends its demo label in Arabic whatever the answer's language, and the
    # model sometimes echoes it too: drop every copy and append the right one
    for label in DEMO_LABEL.values():
        answer = answer.replace(label, "").strip()
    if label_enabled():
        answer = f"{answer}\n\n{DEMO_LABEL[lang]}"
    # main no longer writes a disclaimer into the answer, so there is nothing to swap for
    # the other languages here: the answer arrives in the language of the question and
    # closes with the engineer line when it applies.

    if lang != "ar":
        # A reply for an English or German reader carries no Arabic sentence; a variety name
        # in brackets is the only exception, and it survives this pass.
        answer = strip_arabic_outside_brackets(answer)
    answer = youtube_cards(answer)
    log_sources(session_id, text, lang, turn.get("retrieved") or [])

    suggestions = build_suggestions(
        turn.get("retrieved") or [], language=lang, rag=rag_pipeline, limit=3
    )
    history[-1] = {
        "role": "assistant",
        "content": answer + actions_html(text, answer, lang) + suggestions_html(suggestions, lang),
    }
    yield list(history), ""


def switch_language(choice: str):
    lang = "en" if str(choice).lower().startswith("en") else ("de" if str(choice).lower().startswith("de") else "ar")
    ui = TEXT[lang]
    direction = "ltr" if lang in {"en", "de"} else "rtl"
    align = "left" if lang in {"en", "de"} else "right"
    style = gr.update(
        value=(
            f"<style>#chatbot{{direction:{direction};}}"
            f"#chatbot .message .md,#chatbot .message .message-content{{direction:{direction};}}"
            f"#chatbot .message p,#chatbot .message li,#chatbot .message strong"
            f"{{unicode-bidi:plaintext;text-align:start;}}"
            f"#ask textarea{{direction:{direction};text-align:{align};}}</style>"
        )
    )
    return (
        style,
        gr.update(placeholder=ui["placeholder"], rtl=(lang == "ar")),
        gr.update(value=f'<div id="note">{ui["note"]}</div>'),
        gr.update(value=""),
    )



def _spoken_language_hint(lang: str) -> str:
    return {"ar": "ar", "en": "en", "de": "de"}.get(lang, "ar")


async def respond_media(audio_path, image_path, history: list, session_id: str):
    """A spoken question, a photographed page, or both.

    The words the microphone heard are shown first, so the farmer can see what was
    understood before reading the answer. A photo is answered from the same files as a
    typed question: the model describes what it sees and the corpus supplies the advice.
    """
    history = list(history or [])
    heard = ""
    if audio_path:
        try:
            from python_backend.media import transcribe_audio

            raw = Path(audio_path).read_bytes()
            suffix = Path(audio_path).suffix.lower() or ".wav"
            mime = {
                ".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
                ".m4a": "audio/mp4", ".webm": "audio/webm", ".flac": "audio/flac",
            }.get(suffix, "audio/wav")
            heard = await transcribe_audio(raw, mime_type=mime)
        except Exception as exc:  # a failed transcription must not swallow the photo
            print(f"Transcription failed: {type(exc).__name__}: {exc}", flush=True)
            heard = ""
        if heard:
            history.append({"role": "user", "content": f"🎤 {heard}"})
        else:
            history.append({"role": "user", "content": "🎤 (الصوت ما اتسمعش)"})

    # No placeholder wording of our own: a phrase like "شوف الصورة" reads as a request for
    # a video ("شوف" is a watch word) and sends a photo question down the video path.
    question = heard or ""
    if image_path:
        history.append({"role": "user", "content": "📷 صورة مرفقة"})

    image_b64 = ""
    image_mime = "image/jpeg"
    if image_path:
        import base64 as _b64

        data = Path(image_path).read_bytes()
        suffix = Path(image_path).suffix.lower()
        image_mime = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".heic": "image/heic",
        }.get(suffix, "image/jpeg")
        image_b64 = _b64.b64encode(data).decode()

    if not question and not image_b64:
        history.append({"role": "assistant", "content": "ابعت سؤال بالصوت أو صورة، وأنا أرد."})
        return history, None, None

    # Nothing is answered from a photo before it is known what the photo is: a document with
    # personal details is refused here, before it is sent anywhere for an answer.
    if image_b64 and not heard:
        try:
            from python_backend.media import classify_image

            kind = await classify_image(Path(image_path).read_bytes(), mime_type=image_mime)
        except Exception as exc:
            print(f"Image classification failed: {type(exc).__name__}: {exc}", flush=True)
            kind = "OTHER"
        print(f"Image kind: {kind}", flush=True)
        if kind in {"DOCUMENT", "OTHER"}:
            refusal = (
                "الصور دي مش من نوع اللي بنقبله. بنقبل صور نباتات أو أوراق فيها أسئلة زراعية بس — "
                "من غير وثائق أو بيانات شخصية.\n\n"
                "This kind of image is not accepted. Only plant photos or sheets of farming questions — "
                "no documents or personal data.\n\n"
                "Diese Art von Bild wird nicht angenommen. Nur Pflanzenfotos oder Blätter mit "
                "landwirtschaftlichen Fragen — keine Dokumente oder persönlichen Daten."
            )
            history.append({"role": "assistant", "content": refusal})
            return history, None, None

    # A photographed sheet holds several questions. Each one is retrieved on its own, so the
    # varieties question is answered from the varieties page and not from the planting dates.
    written: list[str] = []
    if image_b64 and not heard:
        try:
            from python_backend.media import read_questions

            written = await read_questions(
                Path(image_path).read_bytes(), mime_type=image_mime
            )
        except Exception as exc:
            print(f"Question reading failed: {type(exc).__name__}: {exc}", flush=True)
    if len(written) > 1:
        parts = []
        for index, item in enumerate(written, start=1):
            # One question on a photographed sheet must not hold the whole sheet: a slow
            # sub-question is skipped and the rest still answer.
            try:
                sub = await asyncio.wait_for(
                    run_advisor_turn(
                        session_id=f"{session_id}-q{index}",
                        user_message=item,
                        channel="web",
                        external_user_id=session_id,
                    ),
                    timeout=TURN_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                print(f"sheet question {index} timed out after {TURN_TIMEOUT_SECONDS}s", flush=True)
                parts.append(f"**{item}**\n{busy_reply(detect_language(item))}")
                continue
            body = (sub.get("answer") or "").strip()
            for label in DEMO_LABEL.values():
                body = body.replace(label, "").strip()
            if body:
                parts.append(f"**{item}**\n{body}")
        answer = youtube_cards("\n\n".join(parts)) if parts else ""
        history.append({"role": "assistant", "content": answer})
        return history, None, None

    spoken_text = question or (written[0] if written else "")
    try:
        turn = await asyncio.wait_for(
            run_advisor_turn(
                session_id=session_id,
                user_message=spoken_text,
                channel="web",
                external_user_id=session_id,
                image_base64=image_b64 or None,
                image_mime=image_mime,
            ),
            timeout=TURN_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        print(f"media turn timed out after {TURN_TIMEOUT_SECONDS}s", flush=True)
        history.append(
            {"role": "assistant", "content": busy_reply(detect_language(spoken_text))}
        )
        return history, None, None
    answer = (turn.get("answer") or "").strip()
    for label in DEMO_LABEL.values():
        answer = answer.replace(label, "").strip()
    answer = youtube_cards(answer)
    history.append(
        {
            "role": "assistant",
            "content": answer + actions_html(spoken_text, answer, detect_language(spoken_text)),
        }
    )
    return history, None, None


# What the farmer can do with one answer: hear it, or say it is wrong. Both buttons sit
# inside the answer itself, so the text they act on travels with them and nothing has to be
# guessed from the chat history on the server.
def actions_html(question: str, answer: str, language: str) -> str:
    labels = TEXT.get(language, TEXT["ar"])
    return (
        '\n\n<div class="ebda-actions" data-lang="' + html.escape(language) + '">'
        '<span class="ebda-q" hidden>' + html.escape(question or "") + "</span>"
        '<span class="ebda-a" hidden>' + html.escape(answer or "") + "</span>"
        '<span class="ebda-l" hidden>' + html.escape(language) + "</span>"
        '<button class="ebda-btn ebda-tts" type="button">' + labels["listen"] + "</button>"
        '<button class="ebda-btn ebda-bad" type="button">' + labels["bad"] + "</button>"
        "</div>"
    )


TTS_DIR = Path(tempfile.gettempdir()) / "ebda-tts"
TURN_TIMEOUT_SECONDS = float(os.environ.get("TURN_TIMEOUT_SECONDS", "45"))
# How many turns the page works on at once. The free tier allows 15 generation calls a
# minute and a question costs one or two, so more than a handful at once only queues.
CHAT_CONCURRENCY = int(os.environ.get("CHAT_CONCURRENCY", "8"))
WORKING_LINE = {
    "ar": "⏳ بدوّر في ملفات الجمعية وبجهّز الرد...",
    "en": "⏳ Searching the association's files and writing the answer...",
    "de": "⏳ Ich durchsuche die Dateien des Vereins und schreibe die Antwort...",
}
FEEDBACK_PATH = Path(os.environ.get("FEEDBACK_PATH", ".local_store/feedback.jsonl"))


async def speak_text(text: str) -> str | None:
    """The answer as a WAV the page plays where it stands: no file lands on the phone."""
    try:
        wav, used = await asyncio.to_thread(speak_wav, text or "", "ar")
    except Exception as exc:  # noqa: BLE001 - a failed voice must never break the page
        print(f"tts failed: {type(exc).__name__}: {exc}", flush=True)
        return None
    if not wav:
        return None
    try:
        TTS_DIR.mkdir(parents=True, exist_ok=True)
        path = TTS_DIR / f"{uuid.uuid4().hex}.wav"
        path.write_bytes(wav)
        print(f"tts ready {used} {len(wav)} bytes", flush=True)
        return str(path)
    except Exception as exc:  # noqa: BLE001
        print(f"tts file failed: {type(exc).__name__}: {exc}", flush=True)
        return None


def _push_feedback(record: dict) -> None:
    """Keep the rating in the association's own private dataset, so a restart cannot lose it."""
    token = os.environ.get("HF_WRITE_TOKEN", "").strip()
    repo = os.environ.get("FEEDBACK_REPO", "mohamed-ramadan11/ebda-feedback").strip()
    if not token or not repo:
        return
    try:
        from huggingface_hub import HfApi, hf_hub_download

        existing = ""
        try:
            local = hf_hub_download(
                repo_id=repo, repo_type="dataset", filename="feedback.jsonl", token=token
            )
            existing = Path(local).read_text(encoding="utf-8")
        except Exception:
            existing = ""
        body = existing + json.dumps(record, ensure_ascii=False) + "\n"
        HfApi(token=token).upload_file(
            path_or_fileobj=body.encode("utf-8"),
            path_in_repo="feedback.jsonl",
            repo_id=repo,
            repo_type="dataset",
            commit_message="A farmer marked an answer as wrong",
        )
    except Exception as exc:  # noqa: BLE001 - the local file still holds the record
        print(f"feedback push failed: {type(exc).__name__}: {exc}", flush=True)


def _push_feedback_sheet(record: dict) -> bool:
    """Append one rating to the association's own Google Sheet.

    Off unless the deployment holds the service-account JSON and the sheet id: a missing
    variable means the sheet is not set up here, and the private dataset still keeps the
    record. Returns whether the row was written.
    """
    credentials = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    sheet_id = os.environ.get("FEEDBACK_SHEET_ID", "").strip()
    if not credentials or not sheet_id:
        return False
    tab = os.environ.get("FEEDBACK_SHEET_TAB", "feedback").strip() or "feedback"
    try:
        import gspread
        from google.oauth2.service_account import Credentials

        # The variable holds the JSON itself, or a path to it when a Space cannot paste it.
        if credentials.lstrip().startswith("{"):
            info = json.loads(credentials)
        else:
            info = json.loads(Path(credentials).read_text(encoding="utf-8"))
        creds = Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        sheet = gspread.authorize(creds).open_by_key(sheet_id).worksheet(tab)
        sheet.append_row(
            [
                record.get("time", ""),
                record.get("language", ""),
                record.get("crop", ""),
                record.get("question", ""),
                record.get("answer", ""),
            ],
            value_input_option="RAW",
        )
        return True
    except Exception as exc:  # noqa: BLE001 - the private dataset still holds the record
        print(f"feedback sheet push failed: {type(exc).__name__}: {exc}", flush=True)
        return False


def flag_answer(question: str, answer: str, language: str) -> str:
    """A farmer said this answer is wrong. Record what was asked and what was answered.

    Nothing about the visitor goes in: no session id, no address, no device. The record is
    the question, the answer, the language, the crop when the question names one, and the
    time.
    """
    lang = (language or "ar").strip().lower()
    if lang not in TEXT:
        lang = "ar"
    record = {
        "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "language": lang,
        "crop": "",
        "question": (question or "").strip()[:2000],
        "answer": (answer or "").strip()[:8000],
    }
    try:
        crops = rag_pipeline.detect_crops(record["question"]) or []
        record["crop"] = (crops[0] if crops else "") or ""
    except Exception:
        record["crop"] = ""
    try:
        FEEDBACK_PATH.parent.mkdir(parents=True, exist_ok=True)
        with FEEDBACK_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print("feedback " + json.dumps(record, ensure_ascii=False), flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"feedback write failed: {type(exc).__name__}: {exc}", flush=True)
        return TEXT[lang]["bad_failed"]
    threading.Thread(target=_push_feedback, args=(record,), daemon=True).start()
    threading.Thread(target=_push_feedback_sheet, args=(record,), daemon=True).start()
    return TEXT[lang]["bad_done"]


def tts_diag() -> str:
    """Which speech models this key can reach, and what the no-answer reply holds.

    Internal on purpose: a developer calls this from a shell. Nothing in the running app
    calls it, and it is not an endpoint on a public page.
    """
    from python_backend.main import _available_crops, _crop_subjects

    names = tts_catalogue()
    wav, used = speak_wav("الري بعد الشتل مباشرة ثم رية المحاياة بعد أسبوع.", "ar")
    try:
        crops = _available_crops()
        probe = f"chunks={len(rag_pipeline.chunks)} crops={crops[:10]} onion={_crop_subjects('البصل')[:6]}"
    except Exception as exc:  # noqa: BLE001
        probe = f"probe failed: {type(exc).__name__}: {exc}"
    return (
        f"models: {names}\nspoken with: {used or 'nothing'} ({len(wav)} bytes)\n{probe}"
    )


JS = """
() => {
  const root = document.documentElement;
  root.classList.remove("dark");
  root.classList.add("light");
  root.setAttribute("data-theme", "light");
  root.style.colorScheme = "light";
  document.body && (document.body.style.colorScheme = "light");

  // One audio context, created on the first tap: phones only allow sound that starts
  // inside a tap, so the context is resumed in the click and the buffer is played on it.
  let ctx = null;
  const context = () => {
    if (!ctx) {
      const C = window.AudioContext || window.webkitAudioContext;
      if (!C) return null;
      ctx = new C();
    }
    return ctx;
  };

  const call = async (api, data) => {
    const started = await fetch("/gradio_api/call/" + api, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({data: data}),
    });
    const {event_id} = await started.json();
    const stream = await fetch("/gradio_api/call/" + api + "/" + event_id);
    const raw = await stream.text();
    let last = null;
    raw.split("\\n").forEach((line) => {
      if (!line.startsWith("data:")) return;
      try { last = JSON.parse(line.slice(5).trim()); } catch (e) { /* keep the previous */ }
    });
    return last;
  };

  window.ebdaSpeak = async (btn) => {
    const box = btn.closest(".ebda-actions");
    if (!box) return;
    const src = box.querySelector(".ebda-a");
    const text = src ? src.textContent : "";
    if (!text.trim()) return;
    const label = btn.dataset.label || btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳";
    try {
      const audioCtx = context();
      if (audioCtx && audioCtx.state === "suspended") await audioCtx.resume();
      const out = await call("speak", [text]);
      const item = Array.isArray(out) ? out[0] : out;
      const url = item && (item.url || (item.path ? "/gradio_api/file=" + item.path : ""));
      if (!url || !audioCtx) throw new Error("no audio");
      const bytes = await (await fetch(url)).arrayBuffer();
      const buffer = await audioCtx.decodeAudioData(bytes);
      const node = audioCtx.createBufferSource();
      node.buffer = buffer;
      node.connect(audioCtx.destination);
      node.onended = () => { btn.textContent = label; btn.disabled = false; };
      node.start();
      btn.textContent = "⏹";
    } catch (e) {
      btn.textContent = label;
      btn.disabled = false;
      console.log("listen failed", e);
    }
  };

  window.ebdaFlag = async (btn) => {
    const box = btn.closest(".ebda-actions");
    if (!box) return;
    const pick = (cls) => { const el = box.querySelector(cls); return el ? el.textContent : ""; };
    const label = btn.dataset.label || btn.textContent;
    btn.disabled = true;
    btn.textContent = "⏳";
    try {
      const out = await call("flag_bad", [pick(".ebda-q"), pick(".ebda-a"), pick(".ebda-l")]);
      const status = Array.isArray(out) ? out[0] : out;
      btn.textContent = typeof status === "string" && status ? status : "🙏";
    } catch (e) {
      btn.disabled = false;
      btn.textContent = label;
      console.log("flag failed", e);
    }
  };

  const wire = () => {
    document.querySelectorAll(".ebda-actions").forEach((box) => {
      if (box.dataset.wired) return;
      box.dataset.wired = "1";
      const speak = box.querySelector(".ebda-tts");
      const bad = box.querySelector(".ebda-bad");
      if (speak) {
        speak.dataset.label = speak.textContent;
        speak.addEventListener("click", (event) => { event.preventDefault(); window.ebdaSpeak(speak); });
      }
      if (bad) {
        bad.dataset.label = bad.textContent;
        bad.addEventListener("click", (event) => { event.preventDefault(); window.ebdaFlag(bad); });
      }
    });
    document.querySelectorAll(".ebda-sug").forEach((sug) => {
      if (sug.dataset.wired) return;
      sug.dataset.wired = "1";
      // A suggestion is the next question: it goes into the box and is sent.
      sug.addEventListener("click", (event) => {
        event.preventDefault();
        const box = document.querySelector("#ask textarea");
        const send = document.querySelector("#sendbtn");
        if (!box || !send) return;
        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set;
        setter.call(box, sug.textContent || "");
        box.dispatchEvent(new Event("input", {bubbles: true}));
        send.click();
      });
    });
  };

  new MutationObserver(wire).observe(document.body, {childList: true, subtree: true});
  setInterval(wire, 1200);
  wire();
  return [];
}
"""


SUGGESTION_TITLE = {
    "ar": "تحب تسأل كمان؟",
    "en": "Ask next",
    "de": "Als Nächstes fragen",
}


def suggestions_html(questions: list[str], language: str) -> str:
    """Up to three next questions, under the two buttons and never above them.

    The two buttons belong to the answer above them; the suggestions open the next step, so
    they sit underneath. More than three would fill a phone screen.
    """
    picked = [question for question in (questions or []) if question][:3]
    if not picked:
        return ""
    title = SUGGESTION_TITLE.get(language, SUGGESTION_TITLE["ar"])
    buttons = "".join(
        f'<button class="ebda-sug" type="button">{html.escape(question)}</button>'
        for question in picked
    )
    return (
        f'\n\n<div class="ebda-suggestions"><div class="ebda-sug-title">{html.escape(title)}</div>'
        f"{buttons}</div>"
    )


def starter_questions(limit: int = 3) -> list[str]:
    """The page's example questions, taken from the evaluation set and only the ones the
    files can actually answer: an example that fails is worse than no example."""
    try:
        path = ROOT / "python_backend" / "eval" / "questions.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        crops = {str(chunk.get("crop") or "").strip() for chunk in rag_pipeline.chunks}
        picked: list[str] = []
        for row in rows:
            if row.get("type") != "answerable":
                continue
            question = str(row.get("question") or "").strip()
            if not question or question in picked:
                continue
            if str(row.get("expected_crop") or "").strip() in crops:
                picked.append(question)
            if len(picked) == limit:
                break
        if picked:
            return picked
    except Exception as exc:  # noqa: BLE001 - the page must still open without examples
        print(f"starter questions failed: {type(exc).__name__}: {exc}", flush=True)
    return [question for _language, question in STARTERS]


with gr.Blocks(
    title="Organic farming advisor",
) as demo:
    gr.HTML(HEADER)
    session = gr.State(lambda: str(uuid.uuid4()))

    if CHUNKS:
        note_html = f'<div id="note">{TEXT["ar"]["note"]}</div>'
    else:
        note_html = (
            '<div id="note">المحتوى لسه مش متحمّل على النسخة دي. '
            "The content is not loaded on this copy yet.</div>"
        )
    note = gr.HTML(note_html)
    direction = gr.HTML("")
    language = gr.Radio(
        choices=["العربية", "English", "Deutsch"],
        value="العربية",
        label="اللغة / Language / Sprache",
        show_label=True,
        elem_id="lang",
    )

    chatbot = gr.Chatbot(
        elem_id="chatbot",
        height=420,
        show_label=False,
        sanitize_html=False,
        avatar_images=(str(ASSETS / "user.svg"), str(ASSETS / "bot.svg")),
        placeholder=TEXT["ar"]["empty"],
    )

    with gr.Row():
        textbox = gr.Textbox(
            elem_id="ask",
            placeholder=TEXT["ar"]["placeholder"],
            show_label=False,
            container=False,
            scale=9,
            rtl=True,
            autofocus=True,
        )
        send = gr.Button(
            "",
            elem_id="sendbtn",
            icon=str(ASSETS / "send.svg"),
            scale=1,
            variant="primary",
        )

    with gr.Row():
        audio_in = gr.Audio(
            sources=["microphone", "upload"],
            type="filepath",
            label="🎤 اسأل بصوتك / Ask by voice",
        )
        image_in = gr.Image(
            type="filepath",
            label="📷 صورة ورقة أسئلة أو نبات / Photo",
        )
        media_send = gr.Button("إرسال الصوت/الصورة", variant="secondary", scale=1)

    gr.Markdown(
        "⚠️ الصوت والصور بيتبعتوا لجوجل (Gemini) للمعالجة. متـرفعش وثائق أو صور فيها بيانات شخصية.\n\n"
        "⚠️ Voice and images are sent to Google (Gemini) for processing. Do not upload documents or "
        "photos that contain personal data.\n\n"
        "⚠️ Audio und Bilder werden zur Verarbeitung an Google (Gemini) gesendet. Keine Dokumente oder "
        "Fotos mit persönlichen Daten hochladen.",
        elem_id="privacy-note",
    )

    # The page calls these two directly; the farmer never sees them.
    with gr.Row(visible=False):
        tts_text = gr.Textbox()
        tts_out = gr.Audio(type="filepath", label="listen")
        tts_fire = gr.Button("speak")
        fb_question = gr.Textbox()
        fb_answer = gr.Textbox()
        fb_language = gr.Textbox()
        fb_status = gr.Textbox()
        fb_fire = gr.Button("flag")

    starter_labels = starter_questions()
    with gr.Row():
        starters = [
            gr.Button(label, size="sm", variant="secondary", elem_classes=["starter"])
            for label in starter_labels
        ]

    language.change(switch_language, inputs=[language], outputs=[direction, textbox, note, send])

    outputs = [chatbot, textbox]
    inputs = [textbox, chatbot, session]
    send.click(respond, inputs=inputs, outputs=outputs)
    textbox.submit(respond, inputs=inputs, outputs=outputs)
    media_send.click(
        respond_media,
        inputs=[audio_in, image_in, chatbot, session],
        outputs=[chatbot, audio_in, image_in],
    )

    tts_fire.click(speak_text, inputs=[tts_text], outputs=[tts_out], api_name="speak")
    fb_fire.click(flag_answer, inputs=[fb_question, fb_answer, fb_language], outputs=[fb_status], api_name="flag_bad")

    for button, text in zip(starters, starter_labels):
        button.click(lambda t=text: t, outputs=textbox).then(respond, inputs=inputs, outputs=outputs)

demo.queue(default_concurrency_limit=CHAT_CONCURRENCY)

if __name__ == "__main__":
    demo.launch(css=CSS, js=JS, head='<meta name="color-scheme" content="light">')
