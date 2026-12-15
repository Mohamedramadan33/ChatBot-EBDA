---
title: Organic farming advisor
emoji: 🌱
colorFrom: green
colorTo: gray
sdk: gradio
sdk_version: 6.33.0
app_file: app.py
pinned: false
license: mit
short_description: Organic farming advisor, Arabic English German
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

### البوت بيعمل إيه

| القدرة | واتساب | ماسنجر | إنستجرام | الديمو |
| --- | --- | --- | --- | --- |
| سؤال مكتوب، والإجابة من ملفات الجمعية مع المصدر | ✓ | ✓ | ✓ | ✓ |
| رسالة صوتية: بتتفرّغ وتتجاوب | ✓ | ✓ | ✓ | ✓ |
| الرد بالصوت (عامية مصرية / إنجليزي / ألماني) | ✓ | ✓ | ✓ | ✓ |
| صورة نبات: تشخيص، والعلاج من ملفات الجمعية | ✓ | ✓ | ✓ | ✓ |
| تحليل تربة أو مياه PDF | ✓ | ✓ | ✓ | ✓ |
| موقع المزرعة: الطقس وتوقيت الرش والري | ✓ | ✓ | ✓ | ✓ |
| أزرار وقوائم مترجمة | ✓ | ✓ | ✓ | — |
| التسجيل في الجمعية خطوة بخطوة | ✓ | ✓ | ✓ | ✓ |
| عربي / إنجليزي / ألماني | ✓ | ✓ | ✓ | ✓ |

ترجمات الأزرار في `python_backend/flow_labels_i18n.json` (اتعملت آلياً ومحتاجة مراجعة).
الرسايل الثابتة في `python_backend/i18n.py`.

### إعداد محلي

- انسخ `.env.example` إلى `.env` وحط فيه `DATA_DIR` (فولدر البيانات بره الريبو) والمفاتيح. الباك إند بيقرا `.env` لوحده.
- نسخة TypeScript محتاجة `firebase-applet-config.json`: انسخ `firebase-applet-config.example.json` واملاه. الملف ده مش بيترفع على git لأنه فيه مفتاح.
- البايثون: استخدم 3.12 (chromadb مش بيدعم 3.15):
  `uv venv --python 3.12 .venv && uv pip install -r requirements.txt -r python_backend/requirements-dev.txt`

### قبل أي نشر

`github/workflows/sync.yml` بيعمل force push للريبو كله (بالبيانات) على Hugging Face Space عام
مع كل push على `main`. اتضاف له خطوة بتمنع النشر لو فيه بيانات خاصة متتبعة، لكن الأفضل تحدده
أو تشيله بعد تنضيف التاريخ.

---

# Organic farming advisor

A chat advisor for organic farming in Arabic, English and German: one point per line, an emoji
that fits the point, and a handoff to a human when the question is beyond the material.

The knowledge lives in a private dataset that this Space reads at startup with a read token
from its secrets. No source document is part of this repository, and nothing here contains
personal data. Without the token the app still starts and says the content is not loaded.

---

# Organic farming advisor

A chat advisor for organic farming in Arabic, English and German: one point per line, an emoji
that fits the point, and a handoff to a human when the question is beyond the material.

The knowledge lives in a private dataset that this Space reads at startup with a read token
from its secrets. No source document is part of this repository, and nothing here contains
personal data. Without the token the app still starts and says the content is not loaded.
