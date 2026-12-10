"""The advisor as a Gradio app for a free-plan Hugging Face Space, in Arabic, English and German.

Free personal accounts can only run Gradio Spaces (Docker Spaces need a paid plan), so
this is the same advisor core behind a Gradio chat: same retrieval, same citations, same
rate limits, same honesty when the corpus has no answer.

The corpus here is synthetic, in all three languages. Nothing in it comes from the
association's files, and the page says so in every language.
"""
from __future__ import annotations

import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gradio as gr

from python_backend.answers import GENERAL_ADVICE_LABEL, NO_EVIDENCE_NOTICE
from python_backend.limits import limiter
from python_backend.main import rag_pipeline, run_advisor_turn

BOOT = rag_pipeline.ingest_directory()
CHUNKS = BOOT.get("chunks_upserted", 0)

ASSETS = ROOT / "assets"
DOC_ICON = (ASSETS / "doc.svg").read_text(encoding="utf-8")

ARABIC = re.compile(r"[\u0600-\u06FF]")
GERMAN_HINTS = {
    "der", "die", "das", "und", "wie", "was", "für", "ist", "ich", "kann", "mein",
    "mit", "von", "nicht", "bei", "oder", "eine", "einen", "dem", "den", "zu", "im",
    "auf", "welche", "wann", "soll", "muss", "brauche", "bekämpfen", "düngen",
}

TEXT = {
    "ar": {
        "title": "مرشد زراعي تجريبي",
        "note": (
            "نسخة تجريبية للعرض: الإجابات من ملفات وهمية كتبتها أنا لتجربة الشكل، "
            "ومش من ملفات الجمعية ولا تعليمات زراعية معتمدة."
        ),
        "placeholder": "اكتب سؤالك الزراعي هنا...",
        "send": "إرسال",
        "sources": "من البيانات التجريبية",
        "empty": "اسأل سؤالاً وستجد الإجابة مع مصادرها هنا",
        "general": "إجابة عامة (مش من الملفات)",
        "rate": "استنى شوية 🙏 أنا برد على ناس كتير في نفس الوقت. جرّب تاني بعد دقيقة.",
        "daily": "وصلت لحد الرسايل اليومي بتاعي معاك. جرّب تاني بكرة، أو ابعت سؤال واحد مجمّع.",
    },
    "en": {
        "note": (
            "Demo build: the answers come from synthetic files written to show the shape of "
            "the product. They are not the association's files and not approved advice."
        ),
        "placeholder": "Type your farming question here...",
        "send": "Send",
        "sources": "From the demo data",
        "empty": "Ask a question and the answer will appear here with its sources",
        "general": "General advice (not from the files)",
        "rate": "One moment 🙏 I'm answering several people at once. Try again in a minute.",
        "daily": "You've reached today's message limit with me. Try again tomorrow, or send one combined question.",
    },
    "de": {
        "note": (
            "Demo-Version: Die Antworten kommen aus synthetischen Dateien, die nur den Aufbau "
            "zeigen. Sie sind nicht die Dateien des Verbands und keine zugelassene Beratung."
        ),
        "placeholder": "Schreib deine Anbaufrage hier...",
        "send": "Senden",
        "sources": "Aus den Demo-Daten",
        "empty": "Stell eine Frage, dann erscheint die Antwort mit ihren Quellen hier",
        "general": "Allgemeine Auskunft (nicht aus den Dateien)",
        "rate": "Einen Moment 🙏 Ich antworte gerade mehreren Leuten. Versuch es in einer Minute wieder.",
        "daily": "Du hast das heutige Nachrichtenlimit erreicht. Versuch es morgen wieder oder schick eine gebündelte Frage.",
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
.chips{margin-top:10px;padding-top:8px;border-top:1px dashed #dce7df;font-size:12px;color:#5d6f64;}
.chips b{display:block;color:#14512f;margin-bottom:5px;font-size:12px;}
.chip{display:inline-block;background:#e8f3ec;color:#14512f;border-radius:12px;
      padding:4px 10px;margin:3px 0 0 6px;font-size:11.5px;line-height:1.5;
      transition:transform .15s ease, box-shadow .15s ease;}
.chip:hover{transform:translateY(-1px);box-shadow:0 2px 6px rgba(20,60,40,.12);}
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

.progress-text{font-family:inherit !important;color:#14512f !important;font-size:12px !important;}
.eta-bar{background:linear-gradient(90deg,#1f6f43,#5aa87c) !important;height:3px !important;border-radius:3px !important;}
"""

HEADER = f"""
<div id="hdr">
  <div class="mark">{(ASSETS / 'leaf.svg').read_text(encoding='utf-8')}</div>
  <div>
    <h1>مرشد زراعي تجريبي · Demo advisor · Demo-Berater</h1>
    <p>عربي · English · Deutsch &nbsp;|&nbsp; نسخة عرض بملفات وهمية · synthetic demo files</p>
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
    if sum(1 for w in words if w in GERMAN_HINTS) >= 2:
        return "de"
    return "en"


def chips_html(hits: list[dict], lang: str) -> str:
    # keep the sources in the language of the question when the corpus has them
    same_language = [h for h in hits if str(h.get("source", "")).endswith(f"_{lang}.md")]
    if same_language:
        hits = same_language
    if not hits:
        return ""
    parts = []
    for hit in hits[:4]:
        axis = (hit.get("axis_label") or "").strip()
        axis = AXIS[lang].get(axis, axis) if lang in AXIS else axis
        where = " · ".join(p for p in [(hit.get("crop") or "").strip(), axis] if p)
        source = (hit.get("source") or "").strip()
        label = f"{where} — {source}" if where else source
        parts.append(f'<span class="chip">{DOC_ICON}{label}</span>')
    return f'\n\n<div class="chips"><b>{TEXT[lang]["sources"]}</b>{"".join(parts)}</div>'


def limit_message(reason: str, lang: str) -> str:
    if reason == "per_day" or reason == "global_day":
        return TEXT[lang]["daily"]
    return TEXT[lang]["rate"]


async def respond(message: str, history: list, session_id: str):
    history = list(history or [])
    text = (message or "").strip()
    if not text:
        return history, ""

    lang = detect_language(text)
    decision = limiter.check(session_id)
    if not decision.allowed:
        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": limit_message(decision.reason, lang)})
        return history, ""

    turn = await run_advisor_turn(
        session_id=session_id,
        user_message=text,
        channel="web",
        external_user_id=session_id,
    )
    answer = (turn.get("answer") or "").strip()

    # the core appends its own Arabic source block; drop it and render ours in the
    # language of the question
    cut = answer.find("\U0001F4C4")
    if cut > 0:
        answer = answer[:cut].rstrip()
    if lang != "ar":
        answer = answer.replace(NO_EVIDENCE_NOTICE, TEXT[lang]["note"])
        answer = answer.replace(GENERAL_ADVICE_LABEL, TEXT[lang]["general"])

    answer += chips_html(turn.get("retrieved") or [], lang)

    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": answer})
    return history, ""


def switch_language(choice: str):
    lang = "en" if str(choice).lower().startswith("en") else ("de" if str(choice).lower().startswith("de") else "ar")
    ui = TEXT[lang]
    direction = "ltr" if lang in {"en", "de"} else "rtl"
    align = "left" if lang in {"en", "de"} else "right"
    style = gr.update(
        value=f"<style>#chatbot{{direction:{direction};}} #chatbot .message{{text-align:{align};}}</style>"
    )
    return (
        style,
        gr.update(placeholder=ui["placeholder"], rtl=(lang == "ar")),
        gr.update(value=f'<div id="note">{ui["note"]}</div>'),
        gr.update(value=""),
    )


with gr.Blocks(title="Demo agronomy advisor") as demo:
    gr.HTML(HEADER)
    session = gr.State(lambda: str(uuid.uuid4()))

    note = gr.HTML(f'<div id="note">{TEXT["ar"]["note"]}</div>')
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
        starters = [
            gr.Button(label, size="sm", variant="secondary", elem_classes=["starter"])
            for _, label in STARTERS
        ]

    language.change(switch_language, inputs=[language], outputs=[direction, textbox, note, send])

    outputs = [chatbot, textbox]
    inputs = [textbox, chatbot, session]
    send.click(respond, inputs=inputs, outputs=outputs)
    textbox.submit(respond, inputs=inputs, outputs=outputs)

    for button, (_, text) in zip(starters, STARTERS):
        button.click(lambda t=text: t, outputs=textbox).then(respond, inputs=inputs, outputs=outputs)

if __name__ == "__main__":
    demo.launch(css=CSS)
