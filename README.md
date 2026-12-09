---
title: Chatbot Ebda
emoji: 🦀
colorFrom: indigo
colorTo: red
sdk: gradio
sdk_version: 6.32.0
python_version: '3.12'
app_file: app.py
pinned: false
license: mit
short_description: AgriPulse RAG Chatbot for EBDA
---

# AgriPulse — EBDA & Economy of Love Organic Agricultural Advisor

المستشار الزراعي الذكي والحساب التفاعلي لـ **الجمعية المصرية للزراعة الحيوية (EBDA)** ومعايير **اقتصاد المحبة (Economy of Love - EoL)** و**ديميتر (DEMETER)**، المبني بـ FastAPI + Gradio 6 + Google Gemini Vision + Open-Meteo.

## المميزات الرئيسية
- **الالتزام الكامل بالزراعة العضوية والحيوية (100% Organic & Biodynamic):** بدون أي توصيات بأسمدة أو مبيدات كيماوية.
- **قاعدة بيانات 67 محصولاً و27 محافظة مصرية:** تشمل المحاصيل الطبية والعطرية، الخضروات، المحاصيل الحقلية، أشجار الفاكهة، والمحاصيل الزيتية والجذرية.
- **تشخيص أمراض النبات بالصور والويب كام (Gemini Vision):** تحليل أوراق النبات والآفات وتقديم خطة علاج عضوية بمعدلات الفدان.
- **توصيات الرش والري بالطقس الحي (Open-Meteo):** حساب سرعة الرياح والحرارة والرطوبة والاحتياج المائي عبر إحداثيات المزرعة.
- **تكامل Meta Webhooks الكامل (WhatsApp & Facebook Messenger):** مع التحقق التشفيري `x-hub-signature-256`، المعالجة غير المتزامنة (`BackgroundTasks`)، منع التكرار (`Idempotency`)، والتقسيم الذكي للرسائل الطويلة (`3800` حرف لواتساب و`1900` لماسنجر).

## متغيرات البيئة (Hugging Face Space Secrets)
أضف المتغيرات التالية في **Settings → Variables and secrets**:
- `GEMINI_API_KEY`
- `META_VERIFY_TOKEN`
- `WHATSAPP_TOKEN`
- `WHATSAPP_PHONE_ID`
- `PAGE_ACCESS_TOKEN`
- `META_APP_SECRET`

---

## حالة الريبو: تلات تطبيقات، واحد هو المعتمد

الريبو فيه تلات نسخ كاملة من نفس البوت:

| الملف | الحالة |
| --- | --- |
| `python_backend/` | **النسخة المعتمدة** — تقطيع على المحاور السبعة، استرجاع هجين، إسناد بالمصدر، مجموعة تقييم، وتحقق من توقيع ويب هوك ميتا. شوف `python_backend/README.md`. |
| `app.py` | نسخة Gradio القديمة اللي بيشاور عليها `app_file` فوق. متسابة زي ما هي. |
| `server.ts` + `src/` | نسخة TypeScript بمخزن متجهات وهمي في JSON. متسابة زي ما هي. |

أي إصلاح في `python_backend` مش بيتطبق تلقائياً على التنتين التانيين، والعكس.

### البيانات مش بتتخزن في الريبو

ملفات الجمعية في `data/` لازم تتحمل وقت التشغيل من مكان خاص (`DATA_DIR`). شوف `data/README.md`.
وفي فحص بيمنع رفع أي ملف بيانات أو `.env` أو مفتاح:

```bash
python3 python_backend/scripts/check_no_private_data.py
```

### قبل أي نشر

`github/workflows/sync.yml` بيعمل force push للريبو كله (بالبيانات) على Hugging Face Space عام
مع كل push على `main`. اتضاف له خطوة بتمنع النشر لو فيه بيانات خاصة متتبعة، لكن الأفضل تحدده
أو تشيله بعد تنضيف التاريخ.

## تشغيل محلي على ويندوز

الواجهة السريعة: `ui_simple.py` — نافذة شات واحدة، عربي RTL، نص حر بدون قوائم، والمصادر تحت كل إجابة.
`app.py` بيفضل زي ما هو: ثلاث شاشات تقليد للقنوات للمقارنة.

**البيانات مش في الريبو** (شوف `data/README.md`). لازم تحدّد مكانها الأول:

```powershell
$env:DATA_DIR = "D:\ebda-data"     # الفولدر اللي فيه ملفات الجمعية
```

بعدها:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-demo.txt

$env:GEMINI_API_KEY = "مفتاحك"      # اختياري، أو حطه في ملف .env
python ui_simple.py                 # http://127.0.0.1:7861
```

- `run-ui.bat` بيعمل نفس الخطوات بدبل كليك (بيسأل عن المفتاح، ومش بيلمس `DATA_DIR`).
- من غير مفتاح: الردود مقتبسة من الملفات مع المصدر، والسؤال اللي مش في الملفات بيترفض بوضوح.
- لو `DATA_DIR` مش متظبط أو الفولدر فاضي: التطبيق بيقوم بـ0 chunks وكل سؤال بيرجع "مش موجود في ملفات الجمعية".
