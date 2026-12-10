"""A local harness for looking at the widget with follow-up questions and rating buttons.

It serves the real widget script and a canned answer in the shape the real endpoint returns
(the suggestions and the demo label come from the same code the app uses), so a screenshot
shows the layout without needing Meta, Gemini or the association's data files.

    python3 dev_harness_followups.py            # http://127.0.0.1:8099/demo?lang=ar
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, ".")

from python_backend import i18n  # noqa: E402
from python_backend.suggestions import build_suggestions  # noqa: E402
from python_backend.widget_embed import WIDGET_JS  # noqa: E402

ANSWER = {
    "ar": "التوتا أبسلوتا أخطر آفة على الطماطم، والعلاج العضوي: زيت نيم مع صابون بوتاسي و Bt كل 5-7 أيام.",
    "en": "Tuta absoluta is the worst tomato pest; organic treatment is neem oil with potassium soap and Bt every 5-7 days.",
    "de": "Tuta absoluta ist der schlimmste Tomatenschädling; organisch mit Neemöl, Kaliseife und Bt alle 5-7 Tage.",
}

SOURCES = {
    "ar": "\n\nالمصادر من ملفات الجمعية:\n1. الطماطم · المكافحة — tomato.csv",
    "en": "\n\nSources from the association's files:\n1. الطماطم · المكافحة — tomato.csv",
    "de": "\n\nQuellen aus den Dateien des Verbands:\n1. الطماطم · المكافحة — tomato.csv",
}

HITS = [
    {"crop": "الطماطم", "axis": "pest_control", "axis_label": "المكافحة", "source": "tomato.csv", "section": "الآفات"},
    {"crop": "الطماطم", "axis": "irrigation", "axis_label": "الري", "source": "tomato.csv", "section": "الري"},
]

QUESTIONS = {
    "ar": "إيه أمراض الطماطم وإزاي أعالجها عضوياً؟",
    "en": "Which diseases does tomato get, and how do I treat them organically?",
    "de": "Welche Krankheiten hat die Tomate, und wie behandle ich sie organisch?",
}

DEMO = """<!doctype html><html lang="{lang}" dir="{dir}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>widget</title>
<style>body{{margin:0;font-family:system-ui,Tahoma,sans-serif;background:#eef1ea;height:100vh}}
#ebda-panel{{height:calc(100vh - 160px) !important}}</style>
</head><body>
<script src="/widget.js" data-api="" data-lang="{lang}"></script>
<script>
window.addEventListener('load', function () {{
  var launcher = document.querySelector('#ebda-launcher');
  if (launcher) launcher.click();
  var input = document.querySelector('#ebda-input');
  var form = document.querySelector('#ebda-form');
  input.value = {question};
  form.dispatchEvent(new Event('submit', {{ cancelable: true }}));
}});
</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the console quiet
        return

    def _send(self, body: str, content_type: str) -> None:
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/widget.js":
            self._send(WIDGET_JS, "application/javascript; charset=utf-8")
            return
        if parsed.path in ("/demo", "/"):
            lang = (parse_qs(parsed.query).get("lang") or ["ar"])[0]
            lang = lang if lang in ("ar", "en", "de") else "ar"
            self._send(
                DEMO.format(
                    lang=lang,
                    dir="rtl" if lang == "ar" else "ltr",
                    question=json.dumps(QUESTIONS[lang], ensure_ascii=False),
                ),
                "text/html; charset=utf-8",
            )
            return
        self._send("not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        if self.path.startswith("/api/feedback"):
            self._send(json.dumps({"feedback_id": "fb_demo", "rating": -1}), "application/json")
            return
        try:
            request = json.loads(raw)
        except Exception:
            request = {}
        lang = i18n.detect_language(request.get("message") or QUESTIONS["ar"])
        questions = build_suggestions(HITS, language=lang, rag=None)
        answer = ANSWER[lang] + SOURCES[lang]
        answer = i18n.add_demo_label(answer, lang)
        self._send(
            json.dumps(
                {
                    "message_id": "msg_demo123",
                    "session_id": request.get("session_id") or "web-demo",
                    "channel": "widget",
                    "route": "rag",
                    "language": lang,
                    "answer": answer,
                    "suggestions": questions,
                    "citations": ["الطماطم · المكافحة (الآفات) — tomato.csv"],
                    "has_evidence": True,
                },
                ensure_ascii=False,
            ),
            "application/json",
        )


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    print(f"serving on http://127.0.0.1:{port}/demo?lang=ar")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()