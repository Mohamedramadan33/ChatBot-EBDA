"""The advisor as a Gradio app, for a free-plan Hugging Face Space.

Free personal accounts can only run Gradio Spaces (Docker Spaces need a paid plan), so
this is the same advisor core behind a Gradio chat: same retrieval, same citations, same
rate limits, same honesty when the corpus has no answer.

The corpus here is synthetic. Nothing in it comes from the association's files, and the
page says so.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gradio as gr

from python_backend.limits import limiter
from python_backend.main import rag_pipeline, run_advisor_turn

BOOT = rag_pipeline.ingest_directory()
CHUNKS = BOOT.get("chunks_upserted", 0)

DEMO_NOTE = (
    "نسخة تجريبية للعرض: الإجابات من ملفات وهمية كتبتها أنا لتجربة الشكل، "
    "ومش من ملفات الجمعية ولا تعليمات زراعية معتمدة."
)

SOURCES_HEADER = "من البيانات التجريبية"


async def respond(message: str, history: list, session_id: str):
    if not (message or "").strip():
        return ""
    decision = limiter.check(session_id)
    if not decision.allowed:
        return decision.message

    turn = await run_advisor_turn(
        session_id=session_id,
        user_message=message.strip(),
        channel="web",
        external_user_id=session_id,
    )
    answer = turn.get("answer") or ""
    # the core already appends its own source block; drop it and print ours, so the
    # label matches the corpus that is actually loaded
    cut = answer.find("\U0001F4C4")
    if cut > 0:
        answer = answer[:cut].rstrip()
    citations = turn.get("citations") or []
    if citations:
        lines = "\n".join(f"{i}. {c}" for i, c in enumerate(citations[:4], start=1))
        answer = f"{answer}\n\n**{SOURCES_HEADER}**\n{lines}"
    return answer


with gr.Blocks(title="مرشد زراعي تجريبي") as demo:
    gr.Markdown(f"## مرشد زراعي تجريبي\n{DEMO_NOTE}\n\nعدد المقاطع المحمّلة: {CHUNKS}")
    session = gr.State(lambda: str(uuid.uuid4()))
    gr.ChatInterface(
        fn=respond,
        additional_inputs=[session],
        examples=[
            ["أفضل سماد عضوي للبصل؟"],
            ["إزاي أعالج الذبابة البيضاء في الطماطم؟"],
            ["إيه الفرق بين السماد البلدي والكمبوست؟"],
        ],
    )

if __name__ == "__main__":
    demo.launch(css=".gradio-container{direction:rtl;text-align:right}")
