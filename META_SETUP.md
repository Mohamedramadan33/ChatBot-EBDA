# ربط البوت بواتساب وفيسبوك

الكود جاهز. اللي فاضل هو حساب ميتا بتاعك، لأن التوكنات والصفحة ملكك أنت مش ملك الكود.

## اللي محتاجينه قبل ما نبدأ

| الحاجة | من فين | تتحط فين |
|---|---|---|
| `META_APP_SECRET` | App settings → Basic → App secret | متغير بيئة على السيرفر |
| `WHATSAPP_VERIFY_TOKEN` | أنت اللي بتختاره (أي كلمة سرية) | متغير بيئة + خانة Verify token في ميتا |
| `WHATSAPP_ACCESS_TOKEN` | WhatsApp → API Setup → Temporary access token (أو System user token دائم) | متغير بيئة |
| `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp → API Setup | متغير بيئة |
| `MESSENGER_VERIFY_TOKEN` | أنت اللي بتختاره (كلمة تانية) | متغير بيئة + خانة Verify token في ميتا |
| `MESSENGER_PAGE_ACCESS_TOKEN` | Messenger → Settings → Access tokens | متغير بيئة |
| `GEMINI_API_KEY` | Google AI Studio | متغير بيئة |
| `DATA_DIR` | مسار ملفات الجمعية على السيرفر | متغير بيئة |

## خطوات واتساب (بالترتيب)

1. افتح developers.facebook.com واعمل App نوعه **Business**.
2. من لوحة التطبيق: Add product → **WhatsApp** → Set up.
3. في WhatsApp → API Setup هتلاقي **Temporary access token** و **Phone number ID**. انسخهم.
   التوكن المؤقت بيخلص بعد 24 ساعة، للاستخدام الجاد اعمل System User token دائم من Business Settings.
4. ضيف رقمك في خانة "To" وابعت رسالة تجريبية من اللوحة نفسها، عشان تتأكد إن الرقم شغال.
5. من WhatsApp → Configuration → Webhook → Edit:
   - **Callback URL**: `https://<عنوان-السيرفر>/webhooks/whatsapp`
   - **Verify token**: نفس الكلمة اللي حطيتها في `WHATSAPP_VERIFY_TOKEN`
   - اضغط Verify and save. لو ظهر خطأ، السيرفر مش شغال أو الكلمة مش متطابقة.
6. بعد ما يتوصل، اضغط **Manage** جنب Webhook fields وعلّم على `messages`.
7. ابعت رسالة واتساب من رقم تاني على رقم البوت، والرد المفروض يوصلك في ثواني.

## خطوات ماسنجر (بالترتيب)

1. نفس التطبيق: Add product → **Messenger** → Set up.
2. اربط **Page** بتاعتك (لازم تكون أدمن عليها).
3. Messenger → Settings → Access Tokens → Generate token للصفحة. انسخه في `MESSENGER_PAGE_ACCESS_TOKEN`.
4. Messenger → Settings → Webhooks → Add Callback URL:
   - **Callback URL**: `https://<عنوان-السيرفر>/webhooks/messenger`
   - **Verify token**: نفس `MESSENGER_VERIFY_TOKEN`
5. علّم على حقول `messages` و `messaging_postbacks` واشترك الصفحة (Add subscriptions → Page → messages).
6. ابعت رسالة للصفحة من حساب تاني، والرد المفروض يوصلك.

## حاجات لازم تعرفها

- **رقم واتساب البوت لازم يكون رقم مستقل**، مش رقمك الشخصي، ومش مسجل على واتساب عادي. ميتا بتدي رقم تجريبي مجاني للتجربة، وده أسهل بداية.
- لحد ما تعمل **Business Verification**، ميتا بتخليك تبعت لعدد محدود من الأرقام المسجلة عندك. الأرقام والقيود بتتغير، فشوفها في اللوحة نفسها قبل ما تعتمد على رقم معين.
- أي رد من البوت بيتحسب على **Gemini quota** بتاعك، عشان كده فيه حد أقصى لكل مستخدم في الكود (`RATE_PER_MINUTE`, `DAILY_PER_USER`, `DAILY_GLOBAL`).
- الـ webhook لازم يكون **HTTPS بشهادة صحيحة**، وميتا بتعيد المحاولة لو السيرفر اتأخر في الرد، فالسيرفر لازم يكون صاحي دايماً.
