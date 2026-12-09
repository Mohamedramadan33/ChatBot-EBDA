"""واجهة محادثة بسيطة (نافذة واحدة) على نفس محرك مستشار EBDA.

الفرق بينها وبين app.py: app.py يعرض ثلاث شاشات تقليد للقنوات (واتساب/ماسنجر/الموقع)
جانب بعضها للمقارنة. الملف ده واجهة شات واحدة نظيفة، عربي RTL، تتشغّل على اللابتوب
وتتطوّر منها.

التشغيل:
    python ui_simple.py
ثم افتح http://127.0.0.1:7861

بدون GEMINI_API_KEY الواجهة تشتغل برضه: الردود مقتبسة من ملفات الجمعية مع المصدر،
والسؤال اللي مفيش له سجل بيُرفض بوضوح. بمفتاح، الردود بتتولّد من نفس الملفات.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from dotenv import load_dotenv

# يقرأ ملف .env اللي جانب الملف ده، عشان مفتاح Gemini يتكتب مرة واحدة في الملف
# بدل ما يتكتب في الترمنال كل مرة. (باقي المشروع مبيقراش .env، والملف هنا هو اللي بيقراه.)
load_dotenv(Path(__file__).with_name(".env"))

import gradio as gr

from python_backend.config import settings
from python_backend.main import rag_pipeline, run_advisor_turn

BOOT = rag_pipeline.ingest_directory()

SUGGESTIONS = [
    "الطماطم بتتسقى إزاي؟",
    "أفضل سماد عضوي للبصل؟",
    "مكافحة البياض الدقيقي في الخيار",
    "شروط اقتصاد المحبة (EoL) إيه؟",
]

CSS = """
.gradio-container {max-width: 1040px !important; margin: 0 auto;}
#chatbot {direction: rtl; text-align: right; border-radius: 14px;}
#chatbot .message {direction: rtl; text-align: right;}
#chatbot .prose {direction: rtl; text-align: right;}
#prompt textarea {direction: rtl; text-align: right; font-size: 15px;}
#suggestions button {font-size: 13px !important;}
footer {display: none !important;}
"""


def mode_banner() -> str:
    if settings.has_gemini():
        return (
            '<div style="background:#ecfdf5;border:1px solid #a7f3d0;color:#065f46;'
            'border-radius:12px;padding:10px 14px;font-size:13px;direction:rtl;text-align:right">'
            "✅ <b>مفتاح Gemini مُهيّأ</b> — الردود مولّدة من ملفات الجمعية، والمصادر تُبنى في الكود لا في النموذج."
            "</div>"
        )
    return (
        '<div style="background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;'
        'border-radius:12px;padding:10px 14px;font-size:13px;direction:rtl;text-align:right">'
        "ℹ️ <b>بدون مفتاح Gemini</b> — الردود مقتبسة من ملفات الجمعية نفسها مع ذكر المصدر. "
        "حطّ المفتاح في متغيّر البيئة <code>GEMINI_API_KEY</code> قبل التشغيل عشان الردود تبقى مولّدة."
        "</div>"
    )


GREETING = {
    "role": "assistant",
    "content": (
        "أهلاً 👋 أنا مستشار الجمعية المصرية للزراعة الحيوية (EBDA).\n\n"
        "اسأل بحرية عن أي محصول: ري، تسميد عضوي، مكافحة حيوية، حصاد، أو شروط "
        "اقتصاد المحبة (EoL) — والجواب دايمًا من ملفات الجمعية مع ذكر المصدر."
    ),
}


async def respond(message: str, history: list[dict[str, str]], session_id: str):
    text = (message or "").strip()
    history = list(history or [])
    if not text:
        return history, "", session_id

    turn = await run_advisor_turn(
        session_id=session_id,
        user_message=text,
        channel="website",
        external_user_id="local-ui",
        present_options=False,
    )
    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": str(turn.get("answer") or "")})
    return history, "", session_id


def new_chat():
    return [GREETING], "", f"local:{uuid.uuid4().hex[:8]}"


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="مستشار EBDA — واجهة محادثة") as demo:
        gr.HTML(
            '<div style="direction:rtl;text-align:right;padding:10px 2px 4px">'
            '<div style="font-size:24px;font-weight:800;color:#0f172a">'
            "🌿 مستشار EBDA الزراعي</div>"
            '<div style="font-size:13px;color:#475569;margin-top:4px">'
            "محادثة واحدة، نص حر بدون قوائم — الجمعية المصرية للزراعة الحيوية واقتصاد المحبة (EoL)."
            "</div></div>"
        )
        gr.HTML(mode_banner())

        session = gr.State(value=f"local:{uuid.uuid4().hex[:8]}")
        chatbot = gr.Chatbot(
            value=[GREETING],
            elem_id="chatbot",
            height=620,
            rtl=True,
            buttons=["copy"],
            label="المحادثة",
        )
        with gr.Row():
            prompt = gr.Textbox(
                placeholder="اكتب سؤالك… مثال: الطماطم بتتسقى إزاي؟",
                show_label=False,
                lines=1,
                max_lines=4,
                scale=8,
                elem_id="prompt",
                container=False,
            )
            send = gr.Button("إرسال", variant="primary", scale=1, min_width=90)

        with gr.Row(elem_id="suggestions"):
            for q in SUGGESTIONS:
                gr.Button(q, size="sm").click(lambda x=q: x, outputs=prompt)

        clear = gr.Button("🔄 محادثة جديدة", size="sm")

        outputs = [chatbot, prompt, session]
        send.click(respond, inputs=[prompt, chatbot, session], outputs=outputs)
        prompt.submit(respond, inputs=[prompt, chatbot, session], outputs=outputs)
        clear.click(new_chat, outputs=[chatbot, prompt, session])

        gr.HTML(
            '<div style="direction:rtl;text-align:right;color:#64748b;font-size:12px;padding-top:8px">'
            "المصادر تحت كل إجابة مبنية من الملفات نفسها، مش من كلام الموديل. "
            "السؤال اللي مش موجود في الملفات بيُرفض بوضوح بدل ما يتألف."
            "</div>"
        )
    return demo


demo = build_ui()

if __name__ == "__main__":
    demo.launch(
        server_name="127.0.0.1",
        server_port=int(os.environ.get("PORT") or "7861"),
        inbrowser=(os.name == "nt"),
        show_error=True,
        theme=gr.themes.Soft(primary_hue="teal"),
        css=CSS,
    )
