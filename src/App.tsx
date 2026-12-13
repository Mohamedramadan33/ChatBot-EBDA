import React, { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Check,
  Copy,
  ImagePlus,
  Info,
  Mic,
  RotateCcw,
  Send,
  Sprout,
  Square,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { translations, type Language } from "./translations";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  imagePreview?: string;
  audioPreview?: string;
  audioDataUrl?: string;
  lang?: Language;
  streaming?: boolean;
}

interface PendingImage {
  previewUrl: string;
  mimeType: string;
  data: string;
}

interface PendingAudio {
  previewUrl: string;
  mimeType: string;
  data: string;
}

async function compressImageFile(file: File): Promise<PendingImage> {
  const objectUrl = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("Invalid image"));
      el.src = objectUrl;
    });

    const maxDim = 1024;
    let { width, height } = img;
    if (width > maxDim || height > maxDim) {
      if (width >= height) {
        height = Math.round((height * maxDim) / width);
        width = maxDim;
      } else {
        width = Math.round((width * maxDim) / height);
        height = maxDim;
      }
    }

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas unavailable");
    ctx.drawImage(img, 0, 0, width, height);

    const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
    const base64 = dataUrl.split(",")[1] ?? "";
    return {
      previewUrl: dataUrl,
      mimeType: "image/jpeg",
      data: base64,
    };
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

const LANGUAGES: Array<{ code: Language; label: string }> = [
  { code: "ar", label: "العربية" },
  { code: "en", label: "English" },
  { code: "de", label: "Deutsch" },
];

export default function App() {
  const [lang, setLang] = useState<Language>("ar");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pendingImage, setPendingImage] = useState<PendingImage | null>(null);
  const [pendingAudio, setPendingAudio] = useState<PendingAudio | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [voiceReplyEnabled, setVoiceReplyEnabled] = useState(false);
  const [playingMsgId, setPlayingMsgId] = useState<string | null>(null);
  const [loadingTtsId, setLoadingTtsId] = useState<string | null>(null);
  const [isWaiting, setIsWaiting] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const t = translations[lang];
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const recordTimerRef = useRef<number | null>(null);
  const activeAudioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = t.dir;
    document.title = t.title;
  }, [lang, t.dir, t.title]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isWaiting]);

  useEffect(() => {
    return () => {
      if (recordTimerRef.current) window.clearInterval(recordTimerRef.current);
      mediaStreamRef.current?.getTracks().forEach((tr) => tr.stop());
      activeAudioRef.current?.pause();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  const stopAllPlayback = () => {
    if (activeAudioRef.current) {
      activeAudioRef.current.pause();
      activeAudioRef.current = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setPlayingMsgId(null);
  };

  const playAudioUrl = (msgId: string, url: string) => {
    stopAllPlayback();
    const audio = new Audio(url);
    activeAudioRef.current = audio;
    setPlayingMsgId(msgId);
    audio.onended = () => {
      setPlayingMsgId((prev) => (prev === msgId ? null : prev));
      if (activeAudioRef.current === audio) activeAudioRef.current = null;
    };
    audio.onerror = () => {
      setPlayingMsgId((prev) => (prev === msgId ? null : prev));
      if (activeAudioRef.current === audio) activeAudioRef.current = null;
    };
    void audio.play().catch(() => {
      setPlayingMsgId((prev) => (prev === msgId ? null : prev));
    });
  };

  const handleListen = async (msg: ChatMessage) => {
    if (playingMsgId === msg.id) {
      stopAllPlayback();
      return;
    }
    if (msg.audioDataUrl) {
      playAudioUrl(msg.id, msg.audioDataUrl);
      return;
    }
    if (!msg.content || loadingTtsId === msg.id) return;

    stopAllPlayback();
    setLoadingTtsId(msg.id);
    try {
      const res = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: msg.content, lang: msg.lang || lang }),
      });
      if (res.ok) {
        const data = (await res.json()) as { mimeType?: string; data?: string };
        if (data.data) {
          const dataUrl = `data:${data.mimeType || "audio/wav"};base64,${data.data}`;
          setMessages((prev) =>
            prev.map((m) => (m.id === msg.id ? { ...m, audioDataUrl: dataUrl } : m))
          );
          playAudioUrl(msg.id, dataUrl);
          return;
        }
      }
      // Browser Web Speech fallback if server TTS is temporarily unavailable
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        const cleanSpoken = msg.content
          .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, "$1")
          .replace(/https?:\/\/\S+/g, "")
          .replace(/[*#`_~]/g, " ");
        const utter = new SpeechSynthesisUtterance(cleanSpoken);
        const targetLang = msg.lang || lang;
        utter.lang = targetLang === "de" ? "de-DE" : targetLang === "en" ? "en-US" : "ar-EG";
        utter.onend = () => setPlayingMsgId((prev) => (prev === msg.id ? null : prev));
        utter.onerror = () => setPlayingMsgId((prev) => (prev === msg.id ? null : prev));
        setPlayingMsgId(msg.id);
        window.speechSynthesis.speak(utter);
      }
    } catch {
      // Ignore playback errors cleanly
    } finally {
      setLoadingTtsId((prev) => (prev === msg.id ? null : prev));
    }
  };

  const cleanupRecordingHandles = () => {
    if (recordTimerRef.current) {
      window.clearInterval(recordTimerRef.current);
      recordTimerRef.current = null;
    }
    mediaStreamRef.current?.getTracks().forEach((tr) => tr.stop());
    mediaStreamRef.current = null;
    mediaRecorderRef.current = null;
    setIsRecording(false);
    setRecordSeconds(0);
  };

  const startRecording = async () => {
    if (isRecording || isWaiting) return;
    setMediaError(null);
    stopAllPlayback();

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setMediaError(t.micDeniedError);
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;

      const preferredTypes = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/mp4",
        "audio/ogg;codecs=opus",
      ];
      const chosenType = preferredTypes.find((mt) => MediaRecorder.isTypeSupported(mt));
      const recorder = chosenType
        ? new MediaRecorder(stream, { mimeType: chosenType })
        : new MediaRecorder(stream);

      audioChunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          audioChunksRef.current.push(ev.data);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setIsRecording(true);
      setRecordSeconds(0);
      recordTimerRef.current = window.setInterval(() => {
        setRecordSeconds((s) => s + 1);
      }, 1000);
    } catch {
      cleanupRecordingHandles();
      setMediaError(t.micDeniedError);
    }
  };

  const stopRecordingToAudio = (): Promise<PendingAudio | null> => {
    return new Promise((resolve) => {
      const recorder = mediaRecorderRef.current;
      if (!recorder || recorder.state === "inactive") {
        cleanupRecordingHandles();
        resolve(null);
        return;
      }

      recorder.onstop = () => {
        const mimeType = recorder.mimeType || "audio/webm";
        const blob = new Blob(audioChunksRef.current, { type: mimeType });
        cleanupRecordingHandles();
        if (blob.size < 64) {
          resolve(null);
          return;
        }
        const reader = new FileReader();
        reader.onloadend = () => {
          const dataUrl = typeof reader.result === "string" ? reader.result : "";
          const base64 = dataUrl.split(",")[1] ?? "";
          if (!base64) {
            resolve(null);
            return;
          }
          resolve({ previewUrl: dataUrl, mimeType, data: base64 });
        };
        reader.onerror = () => resolve(null);
        reader.readAsDataURL(blob);
      };

      recorder.stop();
    });
  };

  const handleStopRecordingClick = async () => {
    const recorded = await stopRecordingToAudio();
    if (recorded) {
      setPendingAudio(recorded);
    }
  };

  const handleCancelRecording = () => {
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.onstop = null;
      recorder.stop();
    }
    audioChunksRef.current = [];
    cleanupRecordingHandles();
  };

  const handleClearChat = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    handleCancelRecording();
    stopAllPlayback();
    setIsWaiting(false);
    setMessages([]);
    setInput("");
    setPendingImage(null);
    setPendingAudio(null);
    setMediaError(null);
    textareaRef.current?.focus();
  };

  const attachFile = async (file: File | undefined | null) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setMediaError(t.invalidImageError);
      return;
    }
    setMediaError(null);
    try {
      const compressed = await compressImageFile(file);
      setPendingImage(compressed);
    } catch {
      setMediaError(t.invalidImageError);
    }
  };

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => {
        setCopiedId((prev) => (prev === id ? null : prev));
      }, 1800);
    } catch {
      // Clipboard blocked in restricted iframe fallback
      const el = document.createElement("textarea");
      el.value = text;
      el.style.position = "fixed";
      el.style.opacity = "0";
      document.body.appendChild(el);
      el.select();
      document.execCommand("copy");
      document.body.removeChild(el);
      setCopiedId(id);
      setTimeout(() => {
        setCopiedId((prev) => (prev === id ? null : prev));
      }, 1800);
    }
  };

  const sendQuestion = async (
    rawText: string,
    explicitImage?: PendingImage | null,
    explicitAudio?: PendingAudio | null
  ) => {
    let audioToSend = explicitAudio !== undefined ? explicitAudio : pendingAudio;
    if (isRecording && explicitAudio === undefined) {
      audioToSend = await stopRecordingToAudio();
    }

    const trimmed = rawText.trim();
    const imageToSend = explicitImage !== undefined ? explicitImage : pendingImage;
    if ((!trimmed && !imageToSend && !audioToSend) || isWaiting) return;

    const userMsgId = `u_${Date.now()}`;
    const userMsg: ChatMessage = {
      id: userMsgId,
      role: "user",
      content:
        trimmed ||
        (audioToSend
          ? t.voiceOnlyLabel
          : imageToSend
            ? t.imageOnlyLabel
            : ""),
      imagePreview: imageToSend?.previewUrl,
      audioPreview: audioToSend?.previewUrl,
    };
    const assistantId = `a_${Date.now() + 1}`;
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      streaming: true,
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setInput("");
    if (explicitImage === undefined) setPendingImage(null);
    if (explicitAudio === undefined) setPendingAudio(null);
    setMediaError(null);
    setIsWaiting(true);

    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: trimmed,
          uiLang: lang,
          voiceReply: voiceReplyEnabled,
          ...(imageToSend
            ? { image: { mimeType: imageToSend.mimeType, data: imageToSend.data } }
            : {}),
          ...(audioToSend
            ? { audio: { mimeType: audioToSend.mimeType, data: audioToSend.data } }
            : {}),
        }),
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        throw new Error(`HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          try {
            const event = JSON.parse(jsonStr) as {
              type: string;
              text?: string;
              lang?: Language;
              mimeType?: string;
              data?: string;
            };
            if (event.type === "meta" && event.lang) {
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, lang: event.lang } : m))
              );
            } else if (event.type === "transcript" && typeof event.text === "string" && event.text.trim()) {
              const spokenText = event.text.trim();
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === userMsgId
                    ? { ...m, content: trimmed ? `${trimmed}\n${spokenText}` : spokenText }
                    : m
                )
              );
            } else if (event.type === "delta" && typeof event.text === "string") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? { ...m, content: m.content + event.text }
                    : m
                )
              );
            } else if (event.type === "audio" && typeof event.data === "string") {
              const dataUrl = `data:${event.mimeType || "audio/wav"};base64,${event.data}`;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, audioDataUrl: dataUrl } : m
                )
              );
              playAudioUrl(assistantId, dataUrl);
            }
          } catch {
            // Ignore malformed SSE fragment
          }
        }
      }

      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? { ...m, streaming: false } : m))
      );
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? {
                ...m,
                content: m.content || t.errorFallback,
                streaming: false,
              }
            : m
        )
      );
    } finally {
      abortRef.current = null;
      setIsWaiting(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendQuestion(input);
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  return (
    <div dir={t.dir} className="min-h-dvh flex flex-col bg-[#f8fafc] text-slate-900">
      {/* Header */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-[#0f766e] text-white">
              <Sprout className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <h1 className="text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
                {t.title}
              </h1>
              <p className="mt-0.5 text-xs text-slate-600 sm:text-sm">
                {t.subtitle}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Language switcher */}
            <div
              role="group"
              aria-label="Language switcher"
              className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5"
            >
              {LANGUAGES.map((item) => {
                const active = lang === item.code;
                return (
                  <button
                    key={item.code}
                    type="button"
                    onClick={() => setLang(item.code)}
                    className={`min-h-[36px] rounded-md px-3 text-xs font-medium transition-colors cursor-pointer sm:text-sm ${
                      active
                        ? "bg-[#0f766e] text-white"
                        : "text-slate-700 hover:bg-slate-200/70"
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>

            {/* Voice reply toggle */}
            <button
              type="button"
              onClick={() => setVoiceReplyEnabled((v) => !v)}
              aria-pressed={voiceReplyEnabled}
              className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors cursor-pointer sm:text-sm ${
                voiceReplyEnabled
                  ? "border-[#0f766e] bg-[#0f766e]/10 text-[#0f766e]"
                  : "border-slate-200 bg-white text-slate-700 hover:border-[#0f766e]/40 hover:text-[#0f766e]"
              }`}
            >
              {voiceReplyEnabled ? (
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>{voiceReplyEnabled ? t.voiceReplyOn : t.voiceReplyOff}</span>
            </button>

            {/* New chat button */}
            <button
              type="button"
              onClick={handleClearChat}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 text-xs font-medium text-slate-700 transition-colors hover:border-[#0f766e]/40 hover:bg-[#0f766e]/5 hover:text-[#0f766e] cursor-pointer sm:text-sm"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t.newChat}</span>
            </button>
          </div>
        </div>

        {/* Single honest limits info line */}
        <div className="border-t border-slate-100 bg-slate-50/80">
          <div className="mx-auto flex w-full max-w-5xl items-start gap-2 px-4 py-2 text-xs text-slate-600 sm:px-6">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#0f766e]" aria-hidden="true" />
            <span>{t.limitsNotice}</span>
          </div>
        </div>
      </header>

      {/* Main full-width chat area */}
      <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-4 py-5 sm:px-6">
        {messages.length === 0 ? (
          <div className="my-auto flex flex-col items-center justify-center py-8 text-center">
            <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white p-5 sm:p-7">
              <p className="text-sm leading-relaxed text-slate-700 sm:text-base">
                {t.emptyLead}
              </p>

              <div className="mt-6 text-start">
                <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-[#0f766e]">
                  {t.samplesHeading}
                </p>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {t.samples.map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      disabled={isWaiting}
                      onClick={() => void sendQuestion(sample, null, null)}
                      className="flex min-h-[44px] w-full items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 px-4 py-2.5 text-start text-sm font-medium text-slate-800 transition-colors hover:border-[#0f766e] hover:bg-[#0f766e]/5 hover:text-[#0f766e] disabled:opacity-50 cursor-pointer"
                    >
                      <span>{sample}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : (
          <div className="flex flex-1 flex-col gap-4 pb-4">
            {messages.map((msg) => {
              const isUser = msg.role === "user";
              return (
                /* Physical left/right alignment: User strictly RIGHT, Assistant strictly LEFT in both RTL and LTR */
                <div
                  key={msg.id}
                  dir="ltr"
                  className={`flex w-full ${isUser ? "justify-end" : "justify-start"}`}
                >
                  <div
                    dir={msg.content ? "auto" : t.dir}
                    className={`relative max-w-[90%] rounded-xl px-4 py-3 sm:max-w-[78%] ${
                      isUser
                        ? "bg-[#0f766e] text-white"
                        : "border border-slate-200 bg-white text-slate-900"
                    }`}
                  >
                    {!isUser && (
                      <div
                        dir={t.dir}
                        className="mb-2 flex items-center justify-between gap-4 border-b border-slate-100 pb-1.5"
                      >
                        <span className="text-xs font-semibold text-[#0f766e]">
                          {t.assistantLabel}
                        </span>
                        {msg.content && !msg.streaming && (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={loadingTtsId === msg.id}
                              onClick={() => void handleListen(msg)}
                              className="inline-flex min-h-[28px] items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-600 transition-colors hover:border-[#0f766e]/40 hover:text-[#0f766e] disabled:opacity-50 cursor-pointer"
                            >
                              {playingMsgId === msg.id ? (
                                <>
                                  <Square className="h-3 w-3 text-[#0f766e]" aria-hidden="true" />
                                  <span>{t.stopAudio}</span>
                                </>
                              ) : (
                                <>
                                  <Volume2 className="h-3 w-3" aria-hidden="true" />
                                  <span>{loadingTtsId === msg.id ? t.loadingAudio : t.listen}</span>
                                </>
                              )}
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleCopy(msg.id, msg.content)}
                              className="inline-flex min-h-[28px] items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-600 transition-colors hover:border-[#0f766e]/40 hover:text-[#0f766e] cursor-pointer"
                            >
                              {copiedId === msg.id ? (
                                <>
                                  <Check className="h-3 w-3 text-[#0f766e]" aria-hidden="true" />
                                  <span>{t.copied}</span>
                                </>
                              ) : (
                                <>
                                  <Copy className="h-3 w-3" aria-hidden="true" />
                                  <span>{t.copy}</span>
                                </>
                              )}
                            </button>
                          </div>
                        )}
                      </div>
                    )}

                    {isUser ? (
                      <div className="space-y-2">
                        {msg.imagePreview && (
                          <img
                            src={msg.imagePreview}
                            alt={msg.content || t.imageOnlyLabel}
                            className="max-h-64 w-auto rounded-lg object-contain border border-white/20"
                          />
                        )}
                        {msg.audioPreview && (
                          <audio
                            controls
                            src={msg.audioPreview}
                            className="h-9 max-w-full"
                          />
                        )}
                        {msg.content && (
                          <p className="whitespace-pre-wrap text-sm leading-relaxed sm:text-[15px]">
                            {msg.content}
                          </p>
                        )}
                      </div>
                    ) : msg.content ? (
                      <div className="space-y-3">
                        <div className="ebda-markdown text-sm sm:text-[15px]">
                          <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                              a: ({ ...props }) => (
                                <a {...props} target="_blank" rel="noopener noreferrer" />
                              ),
                            }}
                          >
                            {msg.content}
                          </ReactMarkdown>
                        </div>
                        {msg.audioDataUrl && (
                          <audio
                            controls
                            src={msg.audioDataUrl}
                            className="h-9 w-full max-w-xs"
                          />
                        )}
                      </div>
                    ) : (
                      <p className="text-sm text-slate-500">{t.typing}</p>
                    )}
                  </div>
                </div>
              );
            })}
            <div ref={scrollEndRef} />
          </div>
        )}
      </main>

      {/* Bottom Composer */}
      <footer
        className="sticky bottom-0 z-20 border-t border-slate-200 bg-white"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const file = e.dataTransfer.files?.[0];
          if (file) void attachFile(file);
        }}
      >
        <div className="mx-auto w-full max-w-5xl px-4 py-3 sm:px-6">
          {mediaError && (
            <p className="mb-2 text-xs text-red-600">{mediaError}</p>
          )}
          {isRecording && (
            <div className="mb-2.5 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
              <div className="flex items-center gap-2 text-xs font-medium text-red-700 sm:text-sm">
                <Mic className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{t.recordingLabel}</span>
                <span className="tabular-nums">
                  {String(Math.floor(recordSeconds / 60)).padStart(2, "0")}:
                  {String(recordSeconds % 60).padStart(2, "0")}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleStopRecordingClick()}
                  className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 hover:border-[#0f766e] hover:text-[#0f766e] cursor-pointer"
                >
                  <Square className="h-3 w-3" aria-hidden="true" />
                  <span>{t.stopRecording}</span>
                </button>
                <button
                  type="button"
                  onClick={handleCancelRecording}
                  aria-label={t.cancelRecording}
                  title={t.cancelRecording}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-red-200 bg-white text-red-600 hover:bg-red-100 cursor-pointer"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          )}
          {pendingAudio && !isRecording && (
            <div className="mb-2.5 flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 p-2">
              <audio controls src={pendingAudio.previewUrl} className="h-9 max-w-[260px]" />
              <span className="flex-1 text-xs text-slate-600">{t.voiceReadyHint}</span>
              <button
                type="button"
                onClick={() => setPendingAudio(null)}
                aria-label={t.cancelRecording}
                title={t.cancelRecording}
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:border-red-300 hover:text-red-600 cursor-pointer"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}
          {pendingImage && (
            <div className="mb-2.5 flex items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 p-2">
              <img
                src={pendingImage.previewUrl}
                alt={t.attachImage}
                className="h-14 w-14 shrink-0 rounded-md object-cover border border-slate-200"
              />
              <span className="flex-1 text-xs text-slate-600">{t.imageSelectedHint}</span>
              <button
                type="button"
                onClick={() => setPendingImage(null)}
                aria-label={t.removeImage}
                title={t.removeImage}
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:border-red-300 hover:text-red-600 cursor-pointer"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}
          <div className="flex items-end gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                void attachFile(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <button
              type="button"
              disabled={isWaiting || isRecording}
              onClick={() => fileInputRef.current?.click()}
              aria-label={t.attachImage}
              title={t.attachImage}
              className="inline-flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-lg border border-slate-300 bg-slate-50 text-slate-700 transition-colors hover:border-[#0f766e] hover:bg-[#0f766e]/5 hover:text-[#0f766e] disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
            >
              <ImagePlus className="h-5 w-5" aria-hidden="true" />
            </button>
            <button
              type="button"
              disabled={isWaiting}
              onClick={() => {
                if (isRecording) {
                  void handleStopRecordingClick();
                } else {
                  void startRecording();
                }
              }}
              aria-label={isRecording ? t.stopRecording : t.recordVoice}
              title={isRecording ? t.stopRecording : t.recordVoice}
              className={`inline-flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-lg border transition-colors disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer ${
                isRecording
                  ? "border-red-400 bg-red-50 text-red-600 hover:bg-red-100"
                  : "border-slate-300 bg-slate-50 text-slate-700 hover:border-[#0f766e] hover:bg-[#0f766e]/5 hover:text-[#0f766e]"
              }`}
            >
              {isRecording ? (
                <Square className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Mic className="h-5 w-5" aria-hidden="true" />
              )}
            </button>
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={handleInputChange}
              onKeyDown={handleKeyDown}
              onPaste={(e) => {
                const items = Array.from(e.clipboardData?.items || []);
                const imgItem = items.find((item) => item.type.startsWith("image/"));
                if (imgItem) {
                  const file = imgItem.getAsFile();
                  if (file) {
                    e.preventDefault();
                    void attachFile(file);
                  }
                }
              }}
              disabled={isWaiting}
              placeholder={t.placeholder}
              aria-label={t.placeholder}
              className="min-h-[44px] max-h-[160px] flex-1 resize-none rounded-lg border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[#0f766e] focus:bg-white focus:outline-none disabled:cursor-not-allowed disabled:opacity-60 sm:text-[15px]"
            />
            <button
              type="button"
              disabled={isWaiting || (!input.trim() && !pendingImage && !pendingAudio && !isRecording)}
              onClick={() => void sendQuestion(input)}
              className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-2 rounded-lg bg-[#0f766e] px-5 text-sm font-semibold text-white transition-colors hover:bg-[#115e59] disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-600 cursor-pointer"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              <span>{isWaiting ? t.typing : t.send}</span>
            </button>
          </div>
          <p className="mt-1.5 text-[11px] text-slate-500">{t.shortcutHint}</p>
        </div>
      </footer>
    </div>
  );
}
