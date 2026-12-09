"""The browser face of the same bot: one Arabic page that talks to /api/chat.

WhatsApp, Messenger and this page all run through the same advisor turn, so a farmer
gets the same answer whichever door they come in by. The page is a single HTML file
with no build step: it is served by the API process, which keeps the Gemini key on the
server and gives a link that can be opened straight from a phone.
"""
from __future__ import annotations

CHAT_PAGE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1f6f43">
<title>مرشد إبْدا الزراعي</title>
<style>
  :root{
    --green:#1f6f43; --green-dark:#14512f; --green-soft:#e8f3ec;
    --ink:#16241c; --muted:#5d6f64; --line:#dce7df; --bg:#f5f7f4;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{height:100%}
  body{
    margin:0;background:var(--bg);color:var(--ink);
    font-family:"Segoe UI","Tahoma","Noto Naskh Arabic",system-ui,-apple-system,sans-serif;
    display:flex;flex-direction:column;height:100dvh;overflow:hidden;
  }
  header{
    background:linear-gradient(135deg,var(--green),var(--green-dark));
    color:#fff;padding:14px 16px 12px;display:flex;gap:12px;align-items:center;
    box-shadow:0 2px 10px rgba(20,60,40,.18);z-index:5;flex:0 0 auto;
  }
  .logo{
    width:38px;height:38px;border-radius:11px;background:rgba(255,255,255,.16);
    display:grid;place-items:center;font-size:20px;flex:0 0 auto;
  }
  header h1{margin:0;font-size:16px;font-weight:700;letter-spacing:0}
  header p{margin:2px 0 0;font-size:12px;opacity:.85}
  main{
    flex:1 1 auto;overflow-y:auto;padding:16px 14px 8px;display:flex;flex-direction:column;gap:10px;
    scroll-behavior:smooth;
  }
  .row{display:flex;gap:8px;max-width:100%}
  .row.user{justify-content:flex-start;flex-direction:row-reverse}
  .bubble{
    max-width:82%;padding:10px 13px;border-radius:16px;line-height:1.65;font-size:15px;
    white-space:pre-wrap;word-wrap:break-word;
  }
  .bot .bubble{background:#fff;border:1px solid var(--line);border-bottom-right-radius:6px;
    box-shadow:0 1px 2px rgba(16,40,28,.05)}
  .user .bubble{background:var(--green);color:#fff;border-bottom-left-radius:6px}
  .bot .bubble strong{color:var(--green-dark)}
  .sources{margin-top:8px;padding-top:8px;border-top:1px dashed var(--line);
    font-size:12px;color:var(--muted)}
  .sources b{display:block;margin-bottom:4px;color:var(--green-dark);font-weight:700}
  .chip{display:inline-block;background:var(--green-soft);color:var(--green-dark);
    border-radius:999px;padding:3px 9px;margin:3px 3px 0 0;font-size:11.5px;max-width:100%;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:top}
  .meta{font-size:11px;color:var(--muted);margin-top:6px}
  .typing{display:inline-flex;gap:4px;align-items:center;padding:2px 0}
  .typing i{width:6px;height:6px;border-radius:50%;background:#9db4a6;display:block;animation:b 1.2s infinite}
  .typing i:nth-child(2){animation-delay:.2s}
  .typing i:nth-child(3){animation-delay:.4s}
  @keyframes b{0%,60%,100%{opacity:.25;transform:translateY(0)}30%{opacity:1;transform:translateY(-3px)}}
  .starters{display:flex;gap:8px;overflow-x:auto;padding:0 14px 10px;flex:0 0 auto;scrollbar-width:none}
  .starters::-webkit-scrollbar{display:none}
  .starter{
    flex:0 0 auto;background:#fff;border:1px solid var(--line);border-radius:999px;
    padding:8px 14px;font-size:13px;color:var(--green-dark);cursor:pointer;
    font-family:inherit;white-space:nowrap;
  }
  .starter:active{background:var(--green-soft)}
  form{
    flex:0 0 auto;display:flex;gap:8px;padding:10px 12px calc(10px + env(safe-area-inset-bottom));
    background:#fff;border-top:1px solid var(--line);align-items:flex-end;
  }
  textarea{
    flex:1 1 auto;resize:none;border:1px solid var(--line);border-radius:20px;
    padding:11px 14px;font-size:15px;font-family:inherit;line-height:1.4;max-height:120px;
    background:var(--bg);color:var(--ink);outline:none;
  }
  textarea:focus{border-color:var(--green);background:#fff}
  button.send{
    flex:0 0 auto;width:44px;height:44px;border-radius:50%;border:0;background:var(--green);
    color:#fff;font-size:18px;display:grid;place-items:center;cursor:pointer;
  }
  button.send:disabled{background:#b6c9bd;cursor:default}
  .footnote{text-align:center;font-size:10.5px;color:var(--muted);padding:0 12px 8px;background:#fff}
</style>
</head>
<body>
<header>
  <div class="logo">🌱</div>
  <div>
    <h1>مرشد إبْدا الزراعي</h1>
    <p>إجابات من ملفات الجمعية: بصل، تسميد عضوي، مكافحة حيوية</p>
  </div>
</header>

<main id="chat" aria-live="polite"></main>

<div class="starters" id="starters">
  <button class="starter" type="button">أفضل سماد عضوي للبصل؟</button>
  <button class="starter" type="button">إزاي أعالج الذبابة البيضاء في الطماطم؟</button>
  <button class="starter" type="button">ميعاد زراعة البصل في مصر؟</button>
  <button class="starter" type="button">إيه الفرق بين السماد البلدي والكمبوست؟</button>
</div>

<form id="composer">
  <textarea id="input" rows="1" placeholder="اكتب سؤالك الزراعي هنا..." enterkeyhint="send"></textarea>
  <button class="send" id="send" type="submit" aria-label="إرسال">➤</button>
</form>
<div class="footnote">إجابات من ملفات الجمعية، وليست بديلاً عن زيارة المرشد الزراعي</div>

<script>
(function(){
  var chat = document.getElementById('chat');
  var form = document.getElementById('composer');
  var input = document.getElementById('input');
  var sendBtn = document.getElementById('send');
  var starters = document.getElementById('starters');
  var busy = false;

  var sessionId = localStorage.getItem('ebda_session');
  if(!sessionId){
    sessionId = 'web-' + Math.random().toString(36).slice(2,10) + '-' + Date.now().toString(36);
    localStorage.setItem('ebda_session', sessionId);
  }

  function el(tag, cls, text){
    var n = document.createElement(tag);
    if(cls) n.className = cls;
    if(text !== undefined) n.textContent = text;
    return n;
  }

  function addUser(text){
    var row = el('div','row user');
    row.appendChild(el('div','bubble',text));
    chat.appendChild(row);
    chat.scrollTop = chat.scrollHeight;
  }

  function addBot(payload){
    var row = el('div','row bot');
    var bubble = el('div','bubble');
    bubble.appendChild(document.createTextNode(payload.answer || 'حصل خطأ غير متوقع.'));
    var cites = payload.citations || [];
    if(cites.length){
      var box = el('div','sources');
      box.appendChild(el('b','', 'من ملفات الجمعية'));
      cites.slice(0,4).forEach(function(c){
        var label = c.source || 'مصدر';
        var extra = [c.crop, c.axis_label, c.section].filter(function(v){ return v; }).join(' · ');
        if(extra) label = extra + ' — ' + label;
        box.appendChild(el('span','chip', label));
      });
      bubble.appendChild(box);
    }
    if(payload.latency_ms){
      var meta = el('div','meta', (payload.latency_ms/1000).toFixed(1) + ' ثانية');
      bubble.appendChild(meta);
    }
    row.appendChild(bubble);
    chat.appendChild(row);
    chat.scrollTop = chat.scrollHeight;
  }

  function addTyping(){
    var row = el('div','row bot');
    row.id = 'typing';
    var bubble = el('div','bubble');
    var t = el('span','typing');
    t.appendChild(el('i')); t.appendChild(el('i')); t.appendChild(el('i'));
    bubble.appendChild(t);
    row.appendChild(bubble);
    chat.appendChild(row);
    chat.scrollTop = chat.scrollHeight;
  }

  function dropTyping(){
    var t = document.getElementById('typing');
    if(t) t.remove();
  }

  function setBusy(state){
    busy = state;
    sendBtn.disabled = state;
  }

  async function ask(text){
    if(busy || !text.trim()) return;
    setBusy(true);
    if(starters) starters.style.display = 'none';
    addUser(text);
    input.value = '';
    input.style.height = 'auto';
    addTyping();
    try{
      var res = await fetch('api/chat', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({session_id: sessionId, message: text, channel:'web', external_user_id: sessionId})
      });
      var data = await res.json().catch(function(){ return {}; });
      dropTyping();
      if(!res.ok){
        addBot({answer: data.detail || 'مش قادر أجاوب دلوقتي. جرّب تاني بعد شوية.'});
      } else {
        addBot(data);
      }
    }catch(e){
      dropTyping();
      addBot({answer: 'النت قطع. اتأكد من الاتصال وجرّب تاني.'});
    }finally{
      setBusy(false);
      input.focus();
    }
  }

  form.addEventListener('submit', function(ev){
    ev.preventDefault();
    ask(input.value);
  });

  input.addEventListener('keydown', function(ev){
    if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ask(input.value); }
  });

  input.addEventListener('input', function(){
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 120) + 'px';
  });

  Array.prototype.forEach.call(document.querySelectorAll('.starter'), function(btn){
    btn.addEventListener('click', function(){ ask(btn.textContent.trim()); });
  });

  addBot({answer:'أهلاً بيك 🌱\\nأنا مرشد الجمعية الزراعي. اسألني عن البصل، التسميد العضوي، الآفات والمكافحة الحيوية، وأنا أجاوبك من ملفات الجمعية نفسها وأقولك المصدر.'});
})();
</script>
</body>
</html>
"""


def render_chat_page() -> str:
    return CHAT_PAGE
