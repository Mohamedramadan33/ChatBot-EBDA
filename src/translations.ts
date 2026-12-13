export type Language = "ar" | "en" | "de";

export interface UiTranslations {
  dir: "rtl" | "ltr";
  title: string;
  subtitle: string;
  limitsNotice: string;
  newChat: string;
  placeholder: string;
  send: string;
  typing: string;
  copy: string;
  copied: string;
  assistantLabel: string;
  userLabel: string;
  samplesHeading: string;
  samples: readonly [string, string, string, string];
  emptyLead: string;
  shortcutHint: string;
  errorFallback: string;
  attachImage: string;
  removeImage: string;
  imageSelectedHint: string;
  imageOnlyLabel: string;
  invalidImageError: string;
  recordVoice: string;
  stopRecording: string;
  cancelRecording: string;
  recordingLabel: string;
  voiceReadyHint: string;
  voiceOnlyLabel: string;
  micDeniedError: string;
  listen: string;
  stopAudio: string;
  loadingAudio: string;
  voiceReplyOn: string;
  voiceReplyOff: string;
}

export const translations: Record<Language, UiTranslations> = {
  ar: {
    dir: "rtl",
    title: "مستشار EBDA الزراعي",
    subtitle: "الجمعية المصرية للزراعة الحيوية - إرشادات الزراعة العضوية والحيوية",
    limitsNotice:
      "ملاحظة: نسخة الويب بتحلل النصوص والصوت والصور وتربطها بملفات الجمعية وفيديوهات يوتيوب مع إمكانية الرد كتابة وصوتياً؛ وتكامل واتساب وماسنجر موجودين في python_backend.",
    newChat: "محادثة جديدة",
    placeholder: "اكتب سؤالك، أو سجل صوت، أو ارفع صورة...",
    send: "إرسال",
    typing: "يكتب...",
    copy: "نسخ",
    copied: "تم النسخ",
    assistantLabel: "مستشار EBDA",
    userLabel: "أنت",
    samplesHeading: "جرّب تسأل من ملفات الجمعية:",
    samples: [
      "الطماطم بتتسقى إزاي؟",
      "أفضل سماد عضوي للبصل؟",
      "مكافحة البياض الدقيقي في الخيار",
      "شروط اقتصاد المحبة (EoL) إيه؟",
    ],
    emptyLead:
      "اسأل كتابة أو بالصوت أو ارفع صورة للورقة أو الثمرة لتحليلها وربطها بإرشادات الجمعية وفيديوهات اليوتيوب.",
    shortcutHint: "Enter للإرسال · Shift+Enter لسطر جديد · يمكنك التحدث بالمايك أو إرفاق صورة",
    errorFallback: "تعذر الاتصال بالخادم دلوقتي. جرّب تبعت سؤالك تاني.",
    attachImage: "إرفاق صورة نبات أو آفة",
    removeImage: "إزالة الصورة",
    imageSelectedHint: "الصورة جاهزة للتحليل والربط ببيانات الجمعية واليوتيوب",
    imageOnlyLabel: "تحليل هذه الصورة",
    invalidImageError: "من فضلك اختر صورة صالحة (JPG أو PNG أو WEBP).",
    recordVoice: "تسجيل رسالة صوتية",
    stopRecording: "إيقاف التسجيل",
    cancelRecording: "إلغاء التسجيل",
    recordingLabel: "جاري التسجيل...",
    voiceReadyHint: "الرسالة الصوتية جاهزة — اضغط إرسال للرد بالصوت والكتابة",
    voiceOnlyLabel: "رسالة صوتية",
    micDeniedError: "تعذر الوصول للميكروفون. تأكد من السماح بصلاحية الميكروفون في المتصفح.",
    listen: "استماع",
    stopAudio: "إيقاف",
    loadingAudio: "جاري التحضير...",
    voiceReplyOn: "الرد الصوتي: مفعل",
    voiceReplyOff: "الرد الصوتي: عند الطلب",
  },
  en: {
    dir: "ltr",
    title: "EBDA Agricultural Advisor",
    subtitle: "Egyptian BioDynamic Association - Organic & Biodynamic Advisory",
    limitsNotice:
      "Note: This web app supports text, voice messages, and plant/pest photos linked with EBDA guidelines and YouTube videos, with both text and spoken replies; WhatsApp/Messenger webhooks remain in python_backend.",
    newChat: "New chat",
    placeholder: "Type a question, record voice, or attach a plant photo...",
    send: "Send",
    typing: "Typing...",
    copy: "Copy",
    copied: "Copied",
    assistantLabel: "EBDA Advisor",
    userLabel: "You",
    samplesHeading: "Try asking from EBDA's files:",
    samples: [
      "How should tomatoes be irrigated?",
      "How do I fertilise onions organically?",
      "Controlling powdery mildew in cucumbers",
      "What are the Economy of Love (EoL) requirements?",
    ],
    emptyLead:
      "Ask by text or voice, or attach a plant photo to diagnose and link with EBDA data and YouTube videos.",
    shortcutHint: "Enter to send · Shift+Enter for new line · Record voice or attach a photo",
    errorFallback: "Could not reach the server right now. Please try sending your question again.",
    attachImage: "Attach plant or pest photo",
    removeImage: "Remove photo",
    imageSelectedHint: "Photo ready for diagnosis and EBDA + YouTube linking",
    imageOnlyLabel: "Analyze this photo",
    invalidImageError: "Please choose a valid image file (JPG, PNG, or WEBP).",
    recordVoice: "Record voice message",
    stopRecording: "Stop recording",
    cancelRecording: "Cancel recording",
    recordingLabel: "Recording...",
    voiceReadyHint: "Voice message ready — press Send for text & voice reply",
    voiceOnlyLabel: "Voice message",
    micDeniedError: "Microphone access was denied. Please allow microphone permission in your browser.",
    listen: "Listen",
    stopAudio: "Stop",
    loadingAudio: "Loading...",
    voiceReplyOn: "Voice reply: On",
    voiceReplyOff: "Voice reply: On demand",
  },
  de: {
    dir: "ltr",
    title: "EBDA Agrarberater",
    subtitle: "Ägyptische Gesellschaft für Biodynamische Landwirtschaft - Beratung für ökologischen Landbau",
    limitsNotice:
      "Hinweis: Diese Web-App unterstützt Text, Sprachnachrichten und Pflanzenfotos mit EBDA-Daten und YouTube-Videos sowie Text- und Sprachantworten; WhatsApp/Messenger-Webhooks verbleiben in python_backend.",
    newChat: "Neuer Chat",
    placeholder: "Frage eingeben, Sprache aufnehmen oder Pflanzenfoto anhängen...",
    send: "Senden",
    typing: "Schreibt...",
    copy: "Kopieren",
    copied: "Kopiert",
    assistantLabel: "EBDA-Berater",
    userLabel: "Sie",
    samplesHeading: "Beispielfragen aus den EBDA-Unterlagen:",
    samples: [
      "Wie werden Tomaten richtig bewässert?",
      "Wie dünge ich Zwiebeln biologisch?",
      "Echter Mehltau bei Gurken biologisch bekämpfen",
      "Welche Voraussetzungen gelten für Economy of Love (EoL)?",
    ],
    emptyLead:
      "Fragen Sie per Text oder Sprache oder laden Sie ein Pflanzenfoto zur Analyse mit EBDA-Daten & YouTube-Videos hoch.",
    shortcutHint: "Enter zum Senden · Shift+Enter für neue Zeile · Mikrofon nutzen oder Foto anhängen",
    errorFallback: "Verbindung zum Server fehlgeschlagen. Bitte versuchen Sie es erneut.",
    attachImage: "Pflanzen- oder Schädlingsfoto anhängen",
    removeImage: "Foto entfernen",
    imageSelectedHint: "Foto bereit für Diagnose und Verknüpfung mit EBDA & YouTube",
    imageOnlyLabel: "Dieses Foto analysieren",
    invalidImageError: "Bitte wählen Sie eine gültige Bilddatei (JPG, PNG oder WEBP).",
    recordVoice: "Sprachnachricht aufnehmen",
    stopRecording: "Aufnahme stoppen",
    cancelRecording: "Aufnahme abbrechen",
    recordingLabel: "Aufnahme läuft...",
    voiceReadyHint: "Sprachnachricht bereit — Senden für Text- & Sprachantwort",
    voiceOnlyLabel: "Sprachnachricht",
    micDeniedError: "Mikrofonzugriff verweigert. Bitte erlauben Sie das Mikrofon im Browser.",
    listen: "Anhören",
    stopAudio: "Stopp",
    loadingAudio: "Lädt...",
    voiceReplyOn: "Sprachantwort: An",
    voiceReplyOff: "Sprachantwort: Bei Bedarf",
  },
};
