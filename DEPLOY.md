# تشغيل البوت على سيرفر عام

التطبيق واحد بيخدم كل حاجة: صفحة الويب على `/`، والـ API على `/api/chat`، وwebhooks واتساب وماسنجر على `/webhooks/whatsapp` و `/webhooks/messenger`.

## المتغيرات المطلوبة

```
GEMINI_API_KEY=...        # مفتاح Google AI Studio
DATA_DIR=/data            # مكان ملفات الجمعية (5 ملفات)
WHATSAPP_VERIFY_TOKEN=... # لما تيجي خطوة واتساب
WHATSAPP_ACCESS_TOKEN=...
WHATSAPP_PHONE_NUMBER_ID=...
MESSENGER_VERIFY_TOKEN=...
MESSENGER_PAGE_ACCESS_TOKEN=...
META_APP_SECRET=...
RATE_PER_MINUTE=6         # اختياري
DAILY_PER_USER=40         # اختياري
DAILY_GLOBAL=400          # اختياري
```

## أي استضافة بتشغل Docker

```bash
docker build -t ebda-bot .
docker run -p 8000:8000 --env-file .env -v /path/to/data:/data ebda-bot
```

بعد كده أي حد يفتح `https://<الدومين>/` من الموبايل ويلاقي صفحة الشات.

## ملاحظات على الاستضافات المجانية

- **الاستضافات اللي بتنام** (زي الطبقة المجانية في بعض المنصات) بتصحى بعد 30-60 ثانية من السكون، وده بيكسر webhook واتساب لأن ميتا بتستنى رد سريع. لو هتستخدم واتساب، اختار استضافة ما بتنامش أو خليها صاحية بمؤقت ping.
- **ملفات الجمعية مش في git** بالعمد. بتنزل من release asset خاص جوه نفس الريبو (`ebda-data`)، أو بترفعها للسيرفر في مجلد وبتظبط `DATA_DIR` عليه.
- من غير `DATA_DIR` صح، البوت بيقوم بـ 0 chunks وبيرد "مش موجود في ملفات الجمعية" على كل سؤال.
