"""The website door: an embeddable chat widget served by the same FastAPI service.

One line on any page:

    <script src="https://<host>/widget.js" data-api="https://<host>"></script>

where <host> is the service root on a standalone API host, or the Space's own /widget
prefix when the page and the API share one Space.

The script builds a launcher and a small chat panel, posts to the same /api/chat the other
two doors use, and keeps its session id in localStorage so the conversation continues
across page loads. No framework, no build step, no external requests: the only network call
is to the advisor itself.

RTL is per message, from the text itself, so an Arabic question and an English answer each
sit in the right direction inside the same thread.
"""
from __future__ import annotations

WIDGET_JS = r"""
(function () {
  var script = document.currentScript;
  if (!script) {
    var all = document.querySelectorAll('script[data-ebda-widget]');
    script = all[all.length - 1];
  }
  if (!script || window.__ebdaWidgetLoaded) return;
  window.__ebdaWidgetLoaded = true;

  var apiBase = (script.getAttribute('data-api') || '').replace(/\/+$/, '');
  if (!apiBase) {
    try { apiBase = new URL(script.src).origin; } catch (e) { apiBase = ''; }
  }
  var lang = (script.getAttribute('data-lang') || (navigator.language || 'en')).slice(0, 2).toLowerCase();
  if (['ar', 'en', 'de'].indexOf(lang) < 0) lang = 'en';

  var STRINGS = {
    ar: { title: 'المستشار الزراعي', sub: 'نسخة عرض · بيانات تجريبية', placeholder: 'اكتب سؤالك…',
          send: 'إرسال', open: 'افتح المستشار الزراعي', close: 'إغلاق', thinking: 'بيفكر…',
          error: 'حصلت مشكلة في الاتصال. جرب تاني.', dir: 'rtl',
          suggest: 'أسئلة تانية من نفس الملفات:', up: 'الإجابة دي مفيدة',
          down: 'الإجابة دي مش مفيدة', thanks: 'شكراً، اتسجل تقييمك.' },
    en: { title: 'Farm advisor', sub: 'Demo build · synthetic data', placeholder: 'Type your question…',
          send: 'Send', open: 'Open the farm advisor', close: 'Close', thinking: 'Thinking…',
          error: 'Something went wrong. Please try again.', dir: 'ltr',
          suggest: 'Related questions from the same files:', up: 'This answer was helpful',
          down: 'This answer was not helpful', thanks: 'Thanks, your rating was saved.' },
    de: { title: 'Landwirtschaftsberater', sub: 'Demo-Version · synthetische Daten', placeholder: 'Schreib deine Frage…',
          send: 'Senden', open: 'Landwirtschaftsberater öffnen', close: 'Schließen', thinking: 'Denkt nach…',
          error: 'Etwas ist schiefgelaufen. Bitte erneut versuchen.', dir: 'ltr',
          suggest: 'Weitere Fragen aus denselben Dateien:', up: 'Diese Antwort war hilfreich',
          down: 'Diese Antwort war nicht hilfreich', thanks: 'Danke, deine Bewertung wurde gespeichert.' }
  };
  var T = STRINGS[lang];

  function sessionId() {
    try {
      var existing = localStorage.getItem('ebda_widget_session');
      if (existing) return existing;
      var fresh = 'web-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      localStorage.setItem('ebda_widget_session', fresh);
      return fresh;
    } catch (e) {
      return 'web-anon-' + Math.random().toString(36).slice(2, 10);
    }
  }
  var session = sessionId();

  var css = '' +
    '#ebda-widget, #ebda-widget * { box-sizing: border-box; }' +
    '#ebda-widget { position: fixed; inset-inline-end: 18px; bottom: 18px; z-index: 2147483000;' +
    ' font-family: system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif; }' +
    '#ebda-launcher { width: 56px; height: 56px; border-radius: 50%; border: 0; cursor: pointer;' +
    ' display: flex; align-items: center; justify-content: center; background: #1f6f43; color: #fff;' +
    ' box-shadow: 0 8px 24px rgba(0,0,0,.22); }' +
    '#ebda-launcher svg { display: block; }' +
    '#ebda-panel { display: none; width: 340px; max-width: calc(100vw - 24px); height: 520px;' +
    ' max-height: calc(100vh - 120px); margin-bottom: 12px; background: #fff; border-radius: 16px;' +
    ' overflow: hidden; box-shadow: 0 18px 48px rgba(0,0,0,.24); flex-direction: column; }' +
    '#ebda-panel.open { display: flex; }' +
    '#ebda-head { background: #1f6f43; color: #fff; padding: 12px 14px; }' +
    '#ebda-head b { display: block; font-size: 15px; }' +
    '#ebda-head span { display: block; font-size: 11px; opacity: .85; margin-top: 2px; }' +
    '#ebda-log { flex: 1; overflow-y: auto; padding: 12px; background: #f6f7f5; }' +
    '.ebda-row { display: flex; margin-bottom: 8px; }' +
    '.ebda-row.user { justify-content: flex-end; }' +
    '.ebda-bubble { max-width: 84%; padding: 9px 12px; border-radius: 14px; font-size: 13.5px;' +
    ' line-height: 1.5; white-space: pre-wrap; word-break: break-word; }' +
    '.ebda-row.bot .ebda-bubble { background: #fff; color: #1c1c1c; border: 1px solid #e4e6e2; }' +
    '.ebda-row.user .ebda-bubble { background: #1f6f43; color: #fff; }' +
    '#ebda-form { display: flex; gap: 8px; padding: 10px; border-top: 1px solid #e6e8e4; background: #fff; }' +
    '#ebda-input { flex: 1; border: 1px solid #d8dbd5; border-radius: 10px; padding: 9px 10px; font-size: 13.5px;' +
    ' font-family: inherit; resize: none; max-height: 84px; }' +
    '#ebda-send { border: 0; border-radius: 10px; background: #1f6f43; color: #fff; padding: 0 14px;' +
    ' font-size: 13.5px; cursor: pointer; }' +
    '#ebda-send[disabled] { opacity: .55; cursor: default; }' +
    '.ebda-extras { margin: -2px 0 10px; }' +
    '.ebda-suggest { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }' +
    '.ebda-chip { border: 1px solid #cfd8cd; background: #fff; color: #1f6f43; border-radius: 12px;' +
    ' padding: 6px 10px; font-size: 12.5px; font-family: inherit; cursor: pointer; text-align: start;' +
    ' max-width: 100%; }' +
    '.ebda-chip:hover { background: #eef4ec; }' +
    '.ebda-thumbs { display: flex; gap: 8px; margin-top: 8px; align-items: center; }' +
    '.ebda-thumb { border: 1px solid #cfd8cd; background: #fff; border-radius: 9px; width: 32px; height: 28px;' +
    ' display: flex; align-items: center; justify-content: center; cursor: pointer; color: #4b5550; padding: 0; }' +
    '.ebda-thumb.down svg { transform: rotate(180deg); }' +
    '.ebda-thumb[disabled] { opacity: .45; cursor: default; }' +
    '.ebda-thanks { font-size: 11.5px; color: #5a655f; }';

  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var root = document.createElement('div');
  root.id = 'ebda-widget';
  root.setAttribute('dir', T.dir);
  root.innerHTML =
    '<div id="ebda-panel" role="dialog" aria-label="' + T.title + '">' +
      '<div id="ebda-head"><b>' + T.title + '</b><span>' + T.sub + '</span></div>' +
      '<div id="ebda-log"></div>' +
      '<form id="ebda-form">' +
        '<textarea id="ebda-input" rows="1" placeholder="' + T.placeholder + '"></textarea>' +
        '<button id="ebda-send" type="submit">' + T.send + '</button>' +
      '</form>' +
    '</div>' +
    '<button id="ebda-launcher" type="button" aria-label="' + T.open + '">' +
      '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">' +
        '<path fill="currentColor" d="M20.5 3.5C10 4.2 4 10.4 4 18.2c0 1.1.2 2.3.6 2.3 8.2 0 16.4-6 15.9-17z"/>' +
        '<path fill="#ffffff" opacity=".55" d="M7 21c1.6-5.4 4.9-9.3 9.4-12"/>' +
      '</svg>' +
    '</button>';
  document.body.appendChild(root);

  var panel = root.querySelector('#ebda-panel');
  var log = root.querySelector('#ebda-log');
  var form = root.querySelector('#ebda-form');
  var input = root.querySelector('#ebda-input');
  var send = root.querySelector('#ebda-send');
  var launcher = root.querySelector('#ebda-launcher');
  var busy = false;

  function isRTL(text) { return /[\u0600-\u06FF]/.test(text || ''); }

  var THUMB_PATH = 'M7 10v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3zm2 9V10l4-7a1 1 0 0 1 1.8.6L14 9h4.5a2 2 0 0 1 2 2.4l-1.2 6A2 2 0 0 1 17.3 19H9z';

  function thumbButton(kind, label, rating, data) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'ebda-thumb ' + kind;
    button.setAttribute('aria-label', label);
    button.setAttribute('title', label);
    button.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">' +
      '<path fill="currentColor" d="' + THUMB_PATH + '"/></svg>';
    button.addEventListener('click', function () {
      button.disabled = true;
      fetch(apiBase + '/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message_id: data.message_id, session_id: session, rating: rating,
          category: 'thumbs', channel: 'widget', language: lang
        })
      }).then(function (response) {
        if (!response.ok) throw new Error('feedback');
        return response.json();
      }).then(function () {
        var note = document.createElement('span');
        note.className = 'ebda-thanks';
        note.textContent = T.thanks;
        button.parentElement.replaceWith(note);
      }).catch(function () {
        button.disabled = false;
      });
    });
    return button;
  }

  function renderExtras(data) {
    var questions = (data && data.suggestions ? data.suggestions : []).slice(0, 3);
    var hasId = Boolean(data && data.message_id);
    if (!questions.length && !hasId) return;
    var extras = document.createElement('div');
    extras.className = 'ebda-extras';
    extras.setAttribute('dir', T.dir);
    if (questions.length) {
      var list = document.createElement('div');
      list.className = 'ebda-suggest';
      questions.forEach(function (question) {
        var chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'ebda-chip';
        chip.setAttribute('dir', isRTL(question) ? 'rtl' : 'ltr');
        chip.textContent = question;
        chip.addEventListener('click', function () {
          if (busy) return;
          input.value = question;
          form.dispatchEvent(new Event('submit', { cancelable: true }));
        });
        list.appendChild(chip);
      });
      extras.appendChild(list);
    }
    if (hasId) {
      var thumbs = document.createElement('div');
      thumbs.className = 'ebda-thumbs';
      thumbs.appendChild(thumbButton('up', T.up, 1, data));
      thumbs.appendChild(thumbButton('down', T.down, -1, data));
      extras.appendChild(thumbs);
    }
    log.appendChild(extras);
    log.scrollTop = log.scrollHeight;
  }

  function addRow(text, who) {
    var row = document.createElement('div');
    row.className = 'ebda-row ' + who;
    var bubble = document.createElement('div');
    bubble.className = 'ebda-bubble';
    // 'auto' lets the browser take the direction from the text itself: an English answer
    // whose sources line is Arabic then reads correctly instead of flipping the bubble.
    bubble.setAttribute('dir', 'auto');
    bubble.textContent = text;
    row.appendChild(bubble);
    log.appendChild(row);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }

  launcher.addEventListener('click', function () {
    panel.classList.toggle('open');
    if (panel.classList.contains('open')) {
      launcher.setAttribute('aria-label', T.close);
      input.focus();
    }
  });

  input.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      form.dispatchEvent(new Event('submit', { cancelable: true }));
    }
  });

  form.addEventListener('submit', function (event) {
    event.preventDefault();
    var text = (input.value || '').trim();
    if (!text || busy) return;
    input.value = '';
    addRow(text, 'user');
    var pending = addRow(T.thinking, 'bot');
    busy = true;
    send.disabled = true;

    fetch(apiBase + '/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: session, message: text, channel: 'widget', external_user_id: session })
    }).then(function (response) {
      return response.json().then(function (data) { return { ok: response.ok, data: data }; });
    }).then(function (result) {
      var answer = '';
      if (result.ok) {
        answer = result.data && result.data.answer ? result.data.answer : T.error;
      } else {
        answer = (result.data && result.data.detail) ? result.data.detail : T.error;
      }
      pending.setAttribute('dir', 'auto');
      pending.textContent = answer;
      if (result.ok && result.data) renderExtras(result.data);
      // If the answer fits, show the whole exchange; if it is taller than the panel, show
      // the start of the answer rather than its last line.
      var rowEl = pending.parentElement;
      var logRect = log.getBoundingClientRect();
      var rowRect = rowEl.getBoundingClientRect();
      if (rowRect.height <= logRect.height - 8) {
        log.scrollTop = log.scrollHeight;
      } else {
        var offset = rowRect.top - logRect.top + log.scrollTop;
        log.scrollTop = Math.max(0, offset - 8);
      }
    }).catch(function () {
      pending.textContent = T.error;
    }).then(function () {
      busy = false;
      send.disabled = false;
      input.focus();
    });
  });
})();
"""

EMBED_TEXT = {
    "ar": {
        "dir": "rtl",
        "title": "ودجت المستشار الزراعي",
        "intro": "دي صفحة تجريبية بتوريك شكل الودجت. سطر واحد زي اللي تحت يتحط في أي صفحة عندك، والودجت بيرد من نفس السيرفر اللي بيرد على واتساب وماسنجر.",
    },
    "en": {
        "dir": "ltr",
        "title": "Farm advisor widget",
        "intro": "A demo page showing the widget. One line, as below, goes on any page of yours, and the widget answers from the same server that answers WhatsApp and Messenger.",
    },
    "de": {
        "dir": "ltr",
        "title": "Widget für den Landwirtschaftsberater",
        "intro": "Eine Demo-Seite, die das Widget zeigt. Eine Zeile, wie unten, kommt auf eine beliebige Seite, und das Widget antwortet vom selben Server wie WhatsApp und Messenger.",
    },
}


def snippet(base_url: str, language: str) -> str:
    return (
        f'<script src="{base_url}/widget.js" data-api="{base_url}" '
        f'data-lang="{language}" data-ebda-widget></script>'
    )


def render_embed_page(base_url: str, language: str = "ar") -> str:
    """The demo page at /embed, showing the exact line a site owner has to paste."""
    lang = language if language in EMBED_TEXT else "ar"
    text = EMBED_TEXT[lang]
    line = snippet(base_url, lang)
    escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        DEMO_PAGE_HTML.replace("__LANG__", lang)
        .replace("__DIR__", text["dir"])
        .replace("__TITLE__", text["title"])
        .replace("__INTRO__", text["intro"])
        .replace("__SNIPPET_ESCAPED__", escaped)
        .replace("__SNIPPET__", escaped)
        .replace("__API_BASE__", base_url)
    )


DEMO_PAGE_HTML = """<!doctype html>
<html lang="__LANG__" dir="__DIR__">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>EBDA advisor widget</title>
  <style>
    body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif;
           background: #eef1ea; color: #1c1c1c; }
    main { max-width: 720px; margin: 0 auto; padding: 48px 20px 140px; }
    h1 { font-size: 26px; margin: 0 0 8px; }
    p { line-height: 1.7; color: #444; }
    code { background: #fff; border: 1px solid #dde1d8; border-radius: 6px; padding: 2px 6px; font-size: 13px; }
    pre { background: #fff; border: 1px solid #dde1d8; border-radius: 10px; padding: 14px; overflow-x: auto;
          font-size: 12.5px; direction: ltr; text-align: left; }
  </style>
</head>
<body>
  <main>
    <h1>__TITLE__</h1>
    <p>__INTRO__</p>
    <p><code>__SNIPPET__</code></p>
    <pre>__SNIPPET_ESCAPED__</pre>
  </main>
  <script src="__API_BASE__/widget.js" data-api="__API_BASE__" data-lang="__LANG__" data-ebda-widget></script>
</body>
</html>
"""
