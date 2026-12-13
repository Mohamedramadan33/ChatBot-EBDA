import "dotenv/config";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import express from "express";
import type { Request, Response } from "express";
import { GoogleGenAI, ThinkingLevel, Type } from "@google/genai";
import { loadAllKnowledgeChunks } from "./server/rag/chunking";
import { AgronomyRAGPipeline } from "./server/rag/pipeline";
import {
  buildGroundedExcerptFallback,
  buildImageDiagnosisFallback,
  buildRefusalAnswer,
  verifyAnswerGrounding,
  type VisionDiagnosisSummary,
} from "./server/rag/answers";
import type { AppLanguage, KnowledgeChunk, RetrievedChunk } from "./server/rag/types";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = 3000;
const GEMINI_MODEL = "gemini-3.1-flash-lite";
const GEMINI_FALLBACK_MODEL = "gemini-4-hydrogen";
const modelCooldownUntil = new Map<string, number>();

function isQuotaError(msg: string): boolean {
  return /429|503|UNAVAILABLE|RESOURCE_EXHAUSTED/i.test(msg);
}

function getAvailableModels(): string[] {
  const now = Date.now();
  return [GEMINI_MODEL, GEMINI_FALLBACK_MODEL].filter(
    (m) => (modelCooldownUntil.get(m) ?? 0) <= now
  );
}

function recordCooldown(model: string, msg: string) {
  if (/GenerateRequestsPerDay/i.test(msg)) {
    modelCooldownUntil.set(model, Date.now() + 60 * 60 * 1000);
  } else if (/429|RESOURCE_EXHAUSTED/i.test(msg)) {
    modelCooldownUntil.set(model, Date.now() + 30 * 1000);
  } else if (/503|UNAVAILABLE|timeout/i.test(msg)) {
    modelCooldownUntil.set(model, Date.now() + 8 * 1000);
  }
}

async function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  let timer: NodeJS.Timeout | undefined;
  const timeoutPromise = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new Error(`timeout_${ms}ms`)), ms);
  });
  try {
    return await Promise.race([promise, timeoutPromise]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

function getGenAIClient(): GoogleGenAI | null {
  const apiKey = process.env.GEMINI_API_KEY?.trim();
  if (!apiKey) return null;
  return new GoogleGenAI({
    apiKey,
    httpOptions: {
      timeout: 15000,
      headers: {
        "User-Agent": "aistudio-build",
      },
    },
  });
}

// speechMetadata and speechConfig require v1beta
function getTtsClient(): GoogleGenAI | null {
  const apiKey = process.env.GEMINI_API_KEY?.trim();
  if (!apiKey) return null;
  return new GoogleGenAI({
    apiKey,
    apiVersion: "v1beta",
    httpOptions: {
      timeout: 25000,
      headers: {
        "User-Agent": "aistudio-build",
      },
    },
  });
}

function loadStaticKnowledge(): { chunks: KnowledgeChunk[]; sources: string[]; cropCount: number } {
  const candidates = [
    path.join(__dirname, "dist", "knowledge-chunks.json"),
    path.join(__dirname, "public", "knowledge-chunks.json"),
  ];

  for (const filePath of candidates) {
    if (fs.existsSync(filePath)) {
      try {
        const parsed = JSON.parse(fs.readFileSync(filePath, "utf-8")) as {
          chunks?: KnowledgeChunk[];
          sources?: string[];
          crop_count?: number;
        };
        if (Array.isArray(parsed.chunks) && parsed.chunks.length > 0) {
          const sources =
            parsed.sources ?? Array.from(new Set(parsed.chunks.map((c) => c.source))).sort();
          const cropCount =
            parsed.crop_count ??
            new Set(parsed.chunks.map((c) => c.crop).filter(Boolean)).size;
          return { chunks: parsed.chunks, sources, cropCount };
        }
      } catch {
        // Fallback below if malformed
      }
    }
  }

  const chunks = loadAllKnowledgeChunks(process.env.DATA_DIR ? path.resolve(process.env.DATA_DIR) : path.join(__dirname, "data"));
  const sources = Array.from(new Set(chunks.map((c) => c.source))).sort();
  const cropCount = new Set(chunks.map((c) => c.crop).filter(Boolean)).size;
  return { chunks, sources, cropCount };
}

function detectQuestionLanguage(text: string, uiLang?: AppLanguage): AppLanguage {
  const clean = (text || "").trim();
  if (/[\u0600-\u06FF]/.test(clean)) return "ar";

  const lower = clean.toLowerCase();
  if (
    /[äöüß]/.test(lower) ||
    /(?:^|[^a-zäöüß])(wie|was|warum|welche|welcher|welches|wo|kann|soll|dünge|düngen|zwiebel|zwiebeln|tomate|tomaten|gurke|gurken|bewässerung|schädlinge|biologisch|ökologisch|boden|kompost|ernte|ich|und|mit|für|ist|sind)(?=[^a-zäöüß]|$)/.test(
      lower
    )
  ) {
    return "de";
  }

  if (/[a-zA-Z]{2,}/.test(clean)) return "en";
  return uiLang ?? "ar";
}

const FALLBACK_MULTILINGUAL_MAP: Array<[RegExp, string]> = [
  [/\b(onion|onions|zwiebel|zwiebeln)\b/i, "البصل"],
  [/\b(tomato|tomatoes|tomate|tomaten)\b/i, "الطماطم"],
  [/\b(cucumber|cucumbers|gurke|gurken)\b/i, "الخيار"],
  [/\b(potato|potatoes|kartoffel|kartoffeln)\b/i, "البطاطس"],
  [/\b(wheat|weizen)\b/i, "القمح"],
  [/\b(garlic|knoblauch)\b/i, "الثوم"],
  [/\b(chamomile|kamille)\b/i, "الكاموميل"],
  [/\b(strawberry|strawberries|erdbeere|erdbeeren)\b/i, "الفراولة"],
  [/\b(olive|olives|oliven)\b/i, "الزيتون"],
  [/\b(basil|basilikum)\b/i, "الريحان"],
  [/\b(mint|minze)\b/i, "النعناع"],
  [/\b(cumin|kümmel|kreuzkümmel)\b/i, "الكمون"],
  [/(?:fertilis\w*|fertiliz\w*|düng\w*|dunge\w*|compost|kompost|organic\s*manure|biologisch|organisch)/i, "التسميد سماد عضوي كمبوست"],
  [/(?:irrigat\w*|water\w*|bewässer\w*|bewasser\w*|gieß\w*)/i, "الري مياه سقي"],
  [/(?:powdery\s*mildew|echter?\s*mehltau|mehltau)/i, "البياض الدقيقي مكافحة"],
  [/(?:pest|pests|disease|biocontrol|schädling\w*|krankheit\w*|pflanzenschutz)/i, "المكافحة الحيوية الآفات والأمراض"],
  [/(?:seed|seeds|sowing|saatgut|aussaat)/i, "البذور التقاوي الزراعة"],
  [/\b(harvest\w*|ernte\w*)\b/i, "الحصاد مواعيد الحصاد"],
  [/\b(storage|post[- ]harvest|lagerung)\b/i, "بعد الحصاد التخزين"],
  [/\b(ebda|egyptian\s+biodynamic\s+association)\b/i, "ebda الجمعية المصرية للزراعة الحيوية"],
  [/\b(organic\s+farming|biodynamic|biodynamisch|ökologischer?\s+landbau|bio-anbau)\b/i, "الزراعة الحيوية الزراعة العضوية ديميتر اقتصاد المحبة"],
  [/\b(yellow\w*|vergilb\w*|chloros\w*)\b/i, "اصفرار ورق تسميد عناصر"],
  [/\b(economy\s+of\s+love|eol|demeter|carbon\s*credit\w*)\b/i, "اقتصاد المحبة شروط ديميتر شهادات الكربون"],
];

function deterministicTranslateKeywords(query: string): string {
  const hits: string[] = [];
  for (const [pattern, arKeywords] of FALLBACK_MULTILINGUAL_MAP) {
    if (pattern.test(query)) {
      hits.push(arKeywords);
    }
  }
  return hits.join(" ").trim();
}

async function translateToArabicSearchQuery(
  query: string,
  lang: AppLanguage,
  ai: GoogleGenAI | null
): Promise<string> {
  if (lang === "ar") return query;
  const fallback = deterministicTranslateKeywords(query);
  // Skip extra API round-trip when our bilingual agronomy dictionary already extracted ≥2 Arabic concepts (e.g. crop + axis)
  if (!ai || fallback.split(/\s+/).filter(Boolean).length >= 3) {
    return fallback || query;
  }

  const models = getAvailableModels();
  for (const model of models) {
    try {
      const response = await withTimeout(
        ai.models.generateContent({
          model,
          contents:
            `Translate the user's agricultural question into short, exact Arabic search keywords ` +
            `(only the Arabic crop name + agronomic topic/pest/certification terms, no punctuation or explanation).\n` +
            `Question (${lang}): ${query}\nArabic keywords:`,
          config:
            model === "gemini-4-hydrogen"
              ? { thinkingConfig: { thinkingLevel: ThinkingLevel.LOW } }
              : undefined,
        }),
        12000
      );
      const translated = (response.text || "").trim().replace(/["«»\n]/g, " ");
      if (/[\u0600-\u06FF]/.test(translated)) {
        return `${translated} ${fallback}`.trim();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      recordCooldown(model, msg);
      if (isQuotaError(msg)) {
        console.log(`[EBDA] Translate quota fallback triggered for ${model}`);
        continue;
      }
      console.warn(`[EBDA] Translate fallback (${model}): ${msg.slice(0, 120)}`);
      break;
    }
  }
  return fallback || query;
}

function buildSystemInstruction(lang: AppLanguage): string {
  const langRule =
    lang === "ar"
      ? "اكتب الرد باللهجة المصرية الزراعية البسيطة والواضحة والمباشرة، بدون أي ترحيب أو مقدمات أو ألقاب."
      : lang === "de"
        ? "Antworten Sie auf klarem, praxisnahem Deutsch, direkt zur Sache und ohne Begrüßungsfloskeln."
        : "Answer in clear, practical English, directly to the point with no greetings or filler.";

  return `You are a highly flexible, practical agricultural advisor for the Egyptian BioDynamic Association (EBDA) & Economy of Love (EoL).

STRICT RULES:
1. Language: ${langRule}
2. Grounded & Flexible Knowledge:
   - When [RETRIEVED EXCERPTS] cover the asked topic, crop, protocol, or EBDA/EoL/DEMETER information directly, prioritize those exact EBDA facts, dosages per feddan, timings, and practices verbatim.
   - When the user asks a broader agricultural question, a natural conversational phrasing, or asks about a crop/case not specifically listed in the excerpts (e.g., mango, avocado, leaf yellowing, starting an organic farm), combine the relevant EBDA principles in the excerpts with practical, accurate **100% Organic & Biodynamic agricultural best practices** (compost, vermicompost, compost tea, rock phosphate, feldspar, neem oil, Bt, Trichoderma, organic chelated trace elements). NEVER refuse a genuine farming or EBDA question and NEVER say "not found in the excerpts".
   - 100% Organic & Biodynamic only: NEVER recommend synthetic/chemical fertilizers (urea, ammonium nitrate, chemical NPK) or chemical pesticides.
3. Structure & Length:
   - Clear, concise, well-structured answer (up to ~180 words unless essential dosages are listed).
   - Start immediately with the direct answer and clearly name the crop or topic.
   - Use crisp bullets for practical steps, timings, rates, or conditions.
   - If the question is slightly vague or broad, answer the most helpful direct interpretation right away without asking menus or questions back.
4. No Sources or File Names:
   - Do NOT write a Sources/References list, citations, or any data file names (.md, .csv, .json) anywhere in your reply.
   - Free text only: NEVER output interactive menus or option lists for the user to pick from.
5. Video Links:
   - When [RELEVANT EBDA YOUTUBE VIDEOS] are provided, include 1–3 relevant links cleanly as clickable Markdown links (- 🎥 [Title](URL)) using ONLY the exact URLs provided.`;
}

const ALLOWED_IMAGE_MIME_TYPES = new Set([
  "image/jpeg",
  "image/png",
  "image/webp",
  "image/gif",
]);

interface UploadedImage {
  mimeType: string;
  data: string;
}

function parseUploadedImage(raw: unknown): UploadedImage | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const mimeType = typeof obj.mimeType === "string" ? obj.mimeType.trim().toLowerCase() : "";
  const data = typeof obj.data === "string" ? obj.data.trim() : "";
  if (!ALLOWED_IMAGE_MIME_TYPES.has(mimeType) || !data || data.length < 32) {
    return null;
  }
  const cleanBase64 = data.replace(/^data:image\/[a-z0-9.+-]+;base64,/i, "");
  return { mimeType, data: cleanBase64 };
}

async function analyzePlantImageWithVision(
  ai: GoogleGenAI | null,
  image: UploadedImage,
  userQuestion: string,
  lang: AppLanguage
): Promise<VisionDiagnosisSummary | null> {
  if (!ai) return null;

  const langHint =
    lang === "de"
      ? "Deutsch"
      : lang === "en"
        ? "English"
        : "Arabic (Egyptian/clear agricultural Arabic)";

  const visionPrompt =
    `Examine this uploaded image carefully as an agricultural plant-pathology & organic agronomy specialist for EBDA (Egypt).\n` +
    (userQuestion ? `User note/question: "${userQuestion}"\n` : "") +
    `Return JSON describing:\n` +
    `- isPlantOrFarm: true if the image shows a plant, leaf, fruit, vegetable, seed, soil, insect, pest, disease, crop, or farm scene; false if completely unrelated (e.g., car, selfie, unrelated document).\n` +
    `- cropArabic: the crop/plant name in Arabic (e.g., "الطماطم", "الخيار", "البطاطس", "البصل", "المانجا", "القمح", "الفراولة", or "" if unclear).\n` +
    `- symptomOrPestArabic: the visible disease, pest, or deficiency in Arabic (e.g., "البياض الدقيقي", "الندوة المتأخرة", "التوتا أبسولوتا", "حشرة المن", "العنكبوت الأحمر", "اصفرار ونقص عناصر", or "").\n` +
    `- visualObservations: 1–2 concise sentences in ${langHint} describing what is actually visible on the plant/leaf/fruit.\n` +
    `- searchKeywordsArabic: 4 to 8 short Arabic search keywords (crop name + pest/symptom + organic action like مكافحة / تسميد / ري) to retrieve matching EBDA protocols and YouTube videos.`;

  const modelsToTry = getAvailableModels();
  for (const model of modelsToTry) {
    const maxAttempts = model === GEMINI_MODEL ? 2 : 1;
    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      try {
        const response = await withTimeout(
          ai.models.generateContent({
            model,
            contents: {
              parts: [
                { inlineData: { mimeType: image.mimeType, data: image.data } },
                { text: visionPrompt },
              ],
            },
            config: {
              responseMimeType: "application/json",
              responseSchema: {
                type: Type.OBJECT,
                properties: {
                  isPlantOrFarm: { type: Type.BOOLEAN },
                  cropArabic: { type: Type.STRING },
                  symptomOrPestArabic: { type: Type.STRING },
                  visualObservations: { type: Type.STRING },
                  searchKeywordsArabic: { type: Type.STRING },
                },
                required: [
                  "isPlantOrFarm",
                  "cropArabic",
                  "symptomOrPestArabic",
                  "visualObservations",
                  "searchKeywordsArabic",
                ],
              },
              ...(model === "gemini-4-hydrogen"
                ? { thinkingConfig: { thinkingLevel: ThinkingLevel.LOW } }
                : {}),
            },
          }),
          14000
        );
        const rawJson = (response.text || "").trim();
        if (!rawJson) continue;
        const parsed = JSON.parse(rawJson) as Partial<VisionDiagnosisSummary>;
        return {
          isPlantOrFarm: parsed.isPlantOrFarm !== false,
          cropArabic: (parsed.cropArabic || "").trim(),
          symptomOrPestArabic: (parsed.symptomOrPestArabic || "").trim(),
          visualObservations: (parsed.visualObservations || "").trim(),
          searchKeywordsArabic: (parsed.searchKeywordsArabic || "").trim(),
        };
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        if (/503|UNAVAILABLE/i.test(msg) && attempt < maxAttempts) {
          await new Promise((r) => setTimeout(r, 600));
          continue;
        }
        recordCooldown(model, msg);
        if (isQuotaError(msg) || /timeout/i.test(msg)) {
          break;
        }
        console.warn(`[EBDA] Vision fallback (${model}): ${msg.slice(0, 120)}`);
        break;
      }
    }
  }
  return null;
}

function formatYoutubeVideosPromptBlock(videoHits: RetrievedChunk[]): string {
  if (videoHits.length === 0) return "";
  const lines = videoHits
    .filter((v) => v.video_url)
    .map((v, idx) => {
      const title = v.video_title || v.section || v.crop || `EBDA Video ${idx + 1}`;
      const cropPart = v.crop ? ` (${v.crop})` : "";
      return `[V${idx + 1}] ${title}${cropPart} — ${v.video_url}`;
    });
  return lines.length > 0 ? `\n\n[RELEVANT EBDA YOUTUBE VIDEOS]\n${lines.join("\n")}` : "";
}

function appendMissingYoutubeLinks(
  answerBody: string,
  videoHits: RetrievedChunk[],
  lang: AppLanguage
): string {
  const validVideos = videoHits.filter((v) => v.video_url);
  if (validVideos.length === 0) return answerBody;
  if (/https?:\/\/(?:www\.)?(?:youtube\.com|youtu\.be)\//i.test(answerBody)) {
    return answerBody;
  }
  const heading =
    lang === "en"
      ? "🎥 **Related EBDA YouTube Videos:**"
      : lang === "de"
        ? "🎥 **Passende EBDA-YouTube-Videos:**"
        : "🎥 **فيديوهات إرشادية مرتبطة من قناة EBDA:**";
  const lines = validVideos.map((v) => {
    const label = v.video_title || v.section || v.crop || "EBDA Video";
    return `- [${label}](${v.video_url})`;
  });
  return `${answerBody.trim()}\n\n${heading}\n${lines.join("\n")}`;
}

function buildPromptWithExcerpts(
  userQuestion: string,
  hits: RetrievedChunk[],
  lang: AppLanguage,
  videoHits: RetrievedChunk[] = [],
  visionSummary: VisionDiagnosisSummary | null = null
): string {
  const nonVideoHits = hits.filter((h) => h.doc_kind !== "video");
  const effectiveHits = nonVideoHits.length > 0 ? nonVideoHits : hits;
  const excerpts = effectiveHits
    .map((hit, idx) => {
      const header = `[${idx + 1}] المحصول: ${hit.crop || "عام"} | المحور: ${hit.axis_label}`;
      const cleanText = hit.text.replace(/\s*\|\s*المصدر:\s*[^\n|]+/g, "");
      return `${header}\n${cleanText}`;
    })
    .join("\n\n---\n\n");

  const visionBlock = visionSummary
    ? `\n\n[VISUAL ANALYSIS SUMMARY]\nالمحصول المحتمل: ${visionSummary.cropArabic || "غير محدد"}\nالعرض/الآفة: ${visionSummary.symptomOrPestArabic || "غير محدد"}\nالملاحظة البصرية: ${visionSummary.visualObservations}`
    : "";

  const videosBlock = formatYoutubeVideosPromptBlock(videoHits);

  const answerInstruction = visionSummary
    ? lang === "ar"
      ? "حلل الصورة المرفقة واشرح التشخيص المحتمل واربطه بالإرشادات العضوية والحيوية 100% من المقتطفات أعلاه، وأضف فيديوهات اليوتيوب المرتبطة إن وجدت (بدون ذكر أي مصادر أو أسماء ملفات):"
      : lang === "de"
        ? "Analysieren Sie das hochgeladene Foto, verknüpfen Sie die Diagnose mit den 100% ökologischen EBDA-Empfehlungen aus den Auszügen und nennen Sie die passenden YouTube-Videos (ohne Quellenliste oder Dateinamen):"
        : "Analyze the uploaded photo, connect the diagnosis to the 100% organic/biodynamic EBDA guidance in the excerpts, and include the relevant YouTube videos below (without listing sources or file names):"
    : lang === "ar"
      ? "أجب بالعامية المصرية مباشرة وبمرونة بالاستفادة من المقتطفات أعلاه ومبادئ الزراعة الحيوية 100% (بدون ذكر أي مصادر أو أسماء ملفات):"
      : lang === "de"
        ? "Antworten Sie direkt und flexibel auf Deutsch auf Basis der obigen Auszüge sowie bewährter 100% bio-dynamischer Prinzipien (ohne Quellenliste oder Dateinamen):"
        : "Answer directly and helpfully in English using the excerpts above and 100% organic/biodynamic principles (without listing sources or file names):";

  const questionText = userQuestion || (lang === "en" ? "Analyze this plant photo." : lang === "de" ? "Bitte analysieren Sie dieses Pflanzenfoto." : "حلل هذه الصورة واربطها بإرشادات الجمعية.");

  return `[RETRIEVED EXCERPTS]\n${excerpts}${visionBlock}${videosBlock}\n\n[USER QUESTION]\n${questionText}\n\n${answerInstruction}`;
}

interface UploadedAudio {
  mimeType: string;
  data: string;
}

function parseUploadedAudio(raw: unknown): UploadedAudio | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const rawMime = typeof obj.mimeType === "string" ? obj.mimeType.trim().toLowerCase() : "";
  const cleanMime = rawMime.split(";")[0].trim();
  const data = typeof obj.data === "string" ? obj.data.trim() : "";
  if (!cleanMime.startsWith("audio/") || !data || data.length < 32) {
    return null;
  }
  const cleanBase64 = data.replace(/^data:audio\/[a-z0-9.+-]+(?:;[^;]+)*;base64,/i, "");
  return { mimeType: cleanMime, data: cleanBase64 };
}

async function transcribeAudioInput(
  ai: GoogleGenAI | null,
  audio: UploadedAudio
): Promise<string> {
  if (!ai) return "";
  try {
    const response = await withTimeout(
      ai.models.generateContent({
        model: "gemini-3.5-transcribe",
        contents: {
          parts: [
            { inlineData: { mimeType: audio.mimeType, data: audio.data } },
            {
              text: "Transcribe the spoken agricultural question accurately in its exact spoken language (Arabic, English, or German), without adding commentary.",
            },
          ],
        },
      }),
      15000
    );
    return (response.text || "").trim();
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    console.warn(`[EBDA] Audio transcription failed: ${msg.slice(0, 140)}`);
    return "";
  }
}

function prepareSpokenScript(markdownText: string): string {
  const cleaned = markdownText
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[🎥📄*#`_~>]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  const maxChars = 550;
  if (cleaned.length <= maxChars) return cleaned;
  const slice = cleaned.slice(0, maxChars);
  const stopIdx = Math.max(slice.lastIndexOf(". "), slice.lastIndexOf("، "), slice.lastIndexOf(" "));
  return stopIdx > maxChars * 0.6 ? slice.slice(0, stopIdx + 1).trim() : slice.trim();
}

async function synthesizeSpeechWav(
  ttsAi: GoogleGenAI | null,
  text: string,
  lang: AppLanguage
): Promise<string | null> {
  if (!ttsAi) return null;
  const spokenText = prepareSpokenScript(text);
  if (!spokenText) return null;

  const stylePrompt =
    lang === "de"
      ? "Clear, friendly agricultural advisor speaking natural German"
      : lang === "en"
        ? "Clear, friendly agricultural advisor speaking natural English"
        : "Clear, warm, practical Egyptian Arabic agricultural advisor";

  try {
    const response = await withTimeout(
      ttsAi.models.generateContent({
        model: "gemini-3.8-flash-lite-tts",
        contents: [
          {
            role: "user",
            parts: [
              {
                text: spokenText,
                speechMetadata: {
                  style: stylePrompt,
                },
              },
            ],
          },
        ],
        config: {
          responseModalities: ["AUDIO"],
          speechConfig: {
            voiceConfig: {
              prebuiltVoiceConfig: { voiceName: "Kore" },
            },
          },
        },
      }),
      22000
    );
    const base64Audio = response.candidates?.[0]?.content?.parts?.[0]?.inlineData?.data;
    return base64Audio || null;
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    console.warn(`[EBDA] TTS generation failed: ${msg.slice(0, 140)}`);
    return null;
  }
}

function localizeNearbyTopics(topics: string[], lang: AppLanguage): string[] {
  if (lang === "ar") return topics;
  return topics.map((t) => {
    if (t.includes("تسويق")) {
      return lang === "de"
        ? "Vermarktung von Bio-Produkten, CO₂-Zertifikate und Economy of Love (EoL)-Standards"
        : "Organic marketing, Carbon Credits, and Economy of Love (EoL) requirements";
    }
    if (t.includes("الطماطم")) {
      return lang === "de"
        ? "Tomaten (Umweltbedingungen, Saatgut, Düngung)"
        : "Tomatoes (Environment, Seeds, Fertilisation)";
    }
    return lang === "de"
      ? "Ökologische Düngung, Bewässerungspläne, biologischer Pflanzenschutz und Economy of Love (EoL)"
      : "Organic fertilisation, irrigation schedules, biocontrol protocols, and Economy of Love (EoL)";
  });
}

function writeSse(res: Response, payload: Record<string, unknown>) {
  res.write(`data: ${JSON.stringify(payload)}\n\n`);
}

async function streamTextChunks(res: Response, fullText: string) {
  // Smooth word/chunk streaming for crisp live typing UX
  const tokens = fullText.match(/\S+\s*/g) || [fullText];
  let i = 0;
  while (i < tokens.length) {
    const batch = tokens.slice(i, i + 3).join("");
    writeSse(res, { type: "delta", text: batch });
    i += 3;
    if (i < tokens.length) {
      await new Promise((r) => setTimeout(r, 14));
    }
  }
}

async function startServer() {
  const { chunks, sources, cropCount } = loadStaticKnowledge();
  const rag = new AgronomyRAGPipeline(chunks);
  const ai = getGenAIClient();
  const ttsAi = getTtsClient();

  console.log(
    `[EBDA Advisor Server] Loaded ${chunks.length} chunks across ${cropCount} crops from ${sources.length} static sources.`
  );

  const app = express();
  app.use(express.json({ limit: "12mb" }));

  app.get("/api/health", (_req: Request, res: Response) => {
    res.json({
      status: "ok",
      chunks: chunks.length,
      crops: cropCount,
      sources,
    });
  });

  app.post("/api/tts", async (req: Request, res: Response) => {
    const text = typeof req.body?.text === "string" ? req.body.text.trim() : "";
    const lang = (["ar", "en", "de"].includes(req.body?.lang) ? req.body.lang : "ar") as AppLanguage;
    if (!text) {
      res.status(400).json({ error: "Empty text" });
      return;
    }
    const base64Wav = await synthesizeSpeechWav(ttsAi, text, lang);
    if (!base64Wav) {
      res.status(503).json({ error: "TTS unavailable" });
      return;
    }
    res.json({ mimeType: "audio/wav", data: base64Wav });
  });

  app.post("/api/chat/stream", async (req: Request, res: Response) => {
    let rawMessage = typeof req.body?.message === "string" ? req.body.message.trim() : "";
    const uiLang = (["ar", "en", "de"].includes(req.body?.uiLang) ? req.body.uiLang : "ar") as AppLanguage;
    const uploadedImage = parseUploadedImage(req.body?.image);
    const uploadedAudio = parseUploadedAudio(req.body?.audio);
    const wantsVoiceReply = Boolean(req.body?.voiceReply) || Boolean(uploadedAudio);

    if (!rawMessage && !uploadedImage && !uploadedAudio) {
      res.status(400).json({ error: "Empty message, image, and audio" });
      return;
    }

    res.setHeader("Content-Type", "text/event-stream; charset=utf-8");
    res.setHeader("Cache-Control", "no-cache, no-transform");
    res.setHeader("Connection", "keep-alive");
    res.flushHeaders?.();

    let lang: AppLanguage = rawMessage ? detectQuestionLanguage(rawMessage, uiLang) : uiLang;

    try {
      if (uploadedAudio) {
        const transcript = await transcribeAudioInput(ai, uploadedAudio);
        if (transcript) {
          writeSse(res, { type: "transcript", text: transcript });
          rawMessage = rawMessage ? `${rawMessage} ${transcript}` : transcript;
          lang = detectQuestionLanguage(rawMessage, uiLang);
        } else if (!rawMessage && !uploadedImage) {
          const failMsg =
            lang === "en"
              ? "I couldn't clearly transcribe that voice message right now. Please try recording again or type your question."
              : lang === "de"
                ? "Die Sprachnachricht konnte leider nicht klar erkannt werden. Bitte sprechen Sie erneut oder tippen Sie Ihre Frage."
                : "مقدرتش أسمع الرسالة الصوتية بوضوح أو الخدمة عليها ضغط مؤقت. جرّب تسجل الصوت تاني أو اكتب سؤالك.";
          writeSse(res, { type: "meta", lang, hasEvidence: false, sources: [] });
          await streamTextChunks(res, failMsg);
          if (wantsVoiceReply) {
            const wav = await synthesizeSpeechWav(ttsAi, failMsg, lang);
            if (wav) writeSse(res, { type: "audio", mimeType: "audio/wav", data: wav });
          }
          writeSse(res, { type: "done" });
          res.end();
          return;
        }
      }
      let visionSummary: VisionDiagnosisSummary | null = null;
      let queryForRag = rawMessage;

      if (uploadedImage) {
        visionSummary = await analyzePlantImageWithVision(ai, uploadedImage, rawMessage, lang);

        if (visionSummary && !visionSummary.isPlantOrFarm && !rawMessage) {
          const nonPlantMsg =
            lang === "en"
              ? "This image doesn't appear to show a plant, crop, soil, or pest. Please upload a clear photo of a plant, leaf, or farm issue and I'll link it with EBDA's organic guidelines and YouTube videos."
              : lang === "de"
                ? "Dieses Bild scheint keine Pflanze, Kulturpflanze, keinen Boden oder Schädling zu zeigen. Bitte laden Sie ein klares Foto einer Pflanze oder eines Feldes hoch, damit ich es mit EBDA-Richtlinien und YouTube-Videos verknüpfen kann."
                : "الصورة دي مش باين فيها نبات أو محصول أو آفة زراعية. ابعت صورة واضحة للورقة أو الثمرة أو التربة، وهحللها وأربطها بإرشادات الجمعية وفيديوهات اليوتيوب فوراً.";
          writeSse(res, { type: "meta", lang, hasEvidence: false, sources: [] });
          await streamTextChunks(res, nonPlantMsg);
          writeSse(res, { type: "done" });
          res.end();
          return;
        }

        if (!visionSummary && !rawMessage) {
          const retryMsg =
            lang === "en"
              ? "Image analysis is temporarily busy right now. Please try again in a few seconds, or write the crop name and symptoms in text so I can give you the EBDA protocol and related YouTube videos."
              : lang === "de"
                ? "Die Bildanalyse ist momentan ausgelastet. Bitte versuchen Sie es in wenigen Sekunden erneut oder beschreiben Sie Pflanze und Symptome kurz als Text."
                : "خدمة تحليل الصور عليها ضغط مؤقت دلوقتي. ممكن تجرب تبعت الصورة تاني بعد ثواني، أو تكتب اسم المحصول والأعراض اللي ظاهرة وهجيبلك العلاج العضوي وفيديوهات اليوتيوب المرتبطة فوراً.";
          writeSse(res, { type: "meta", lang, hasEvidence: false, sources: [] });
          await streamTextChunks(res, retryMsg);
          writeSse(res, { type: "done" });
          res.end();
          return;
        }

        const visionTerms = visionSummary
          ? [
              visionSummary.cropArabic,
              visionSummary.symptomOrPestArabic,
              visionSummary.searchKeywordsArabic,
            ]
              .filter(Boolean)
              .join(" ")
          : "";
        queryForRag = [visionTerms, rawMessage].filter(Boolean).join(" ").trim();
      }

      const textSearchBase = await translateToArabicSearchQuery(
        rawMessage || queryForRag,
        lang,
        ai
      );
      const combinedSearchQuery = uploadedImage
        ? `${visionSummary?.cropArabic || ""} ${visionSummary?.symptomOrPestArabic || ""} ${visionSummary?.searchKeywordsArabic || ""} ${textSearchBase}`.trim()
        : textSearchBase;

      const retrieval = rag.retrieve(combinedSearchQuery, 5);

      if (!uploadedImage && (!retrieval.gate.answerable || retrieval.hits.length === 0)) {
        const nearby = localizeNearbyTopics(retrieval.nearbyTopics, lang);
        const refusal = buildRefusalAnswer(lang, nearby);
        writeSse(res, { type: "meta", lang, hasEvidence: false, sources: [] });
        await streamTextChunks(res, refusal);
        writeSse(res, { type: "done" });
        res.end();
        return;
      }

      const explicitCrops =
        retrieval.gate.crops.length > 0
          ? retrieval.gate.crops
          : visionSummary?.cropArabic
            ? rag.detectCrops(visionSummary.cropArabic)
            : [];
      const videoHits = rag.retrieveVideos(combinedSearchQuery, explicitCrops, uploadedImage ? 3 : 2);
      const effectiveKnowledgeHits =
        retrieval.hits.length > 0
          ? retrieval.hits
          : rag.retrieve("الزراعة الحيوية مكافحة تسميد", 4).hits;

      writeSse(res, { type: "meta", lang, hasEvidence: true, sources: [] });

      let answerBody = "";
      if (ai) {
        const promptText = buildPromptWithExcerpts(
          rawMessage,
          effectiveKnowledgeHits,
          lang,
          videoHits,
          visionSummary
        );
        const contentsPayload = uploadedImage
          ? {
              parts: [
                { inlineData: { mimeType: uploadedImage.mimeType, data: uploadedImage.data } },
                { text: promptText },
              ],
            }
          : promptText;

        const modelsToTry = getAvailableModels();
        for (const model of modelsToTry) {
          const maxAttempts = model === GEMINI_MODEL ? 2 : 1;
          for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            try {
              const response = await withTimeout(
                ai.models.generateContent({
                  model,
                  contents: contentsPayload,
                  config:
                    model === "gemini-4-hydrogen"
                      ? {
                          systemInstruction: buildSystemInstruction(lang),
                          thinkingConfig: { thinkingLevel: ThinkingLevel.LOW },
                        }
                      : {
                          systemInstruction: buildSystemInstruction(lang),
                        },
                }),
                14000
              );
              answerBody = (response.text || "").trim();
              if (answerBody) break;
            } catch (err) {
              const msg = err instanceof Error ? err.message : String(err);
              const isTransient503 = /503|UNAVAILABLE/i.test(msg);
              if (isTransient503 && attempt < maxAttempts) {
                await new Promise((r) => setTimeout(r, 600));
                continue;
              }
              recordCooldown(model, msg);
              if (isQuotaError(msg) || /timeout/i.test(msg)) {
                console.log(`[EBDA] Cooldown activated for ${model}; trying next/fallback.`);
                break;
              }
              console.log(`[EBDA] Generation fallback (${model}): ${msg.slice(0, 100)}`);
              break;
            }
          }
          if (answerBody) break;
        }
      }

      // Deterministic fact & chemical safety check
      const hasNamedDbCrop = retrieval.gate.crops.length > 0;
      const topIsStrongProtocol =
        effectiveKnowledgeHits[0]?.doc_kind === "record" &&
        effectiveKnowledgeHits[0]?.lexical_score >= 2.0;
      const check = verifyAnswerGrounding(
        answerBody,
        [...effectiveKnowledgeHits, ...videoHits],
        !uploadedImage && (hasNamedDbCrop || topIsStrongProtocol)
      );
      if (!check.ok) {
        console.warn(`[Grounding fallback triggered] reason=${check.reason}`);
        answerBody = uploadedImage
          ? buildImageDiagnosisFallback(visionSummary, effectiveKnowledgeHits, videoHits, lang)
          : buildGroundedExcerptFallback(effectiveKnowledgeHits, lang);
      } else if (uploadedImage) {
        answerBody = appendMissingYoutubeLinks(answerBody, videoHits, lang);
      }

      // Clean any accidental model-written sources footer so deterministic footer isn't duplicated
      answerBody = answerBody
        .replace(/\n{1,2}(?:📄\s*)?\*{0,2}(?:المصادر من ملفات الجمعية|Sources from EBDA files|Quellen aus den EBDA-Unterlagen)[\s\S]*$/i, "")
        .trim();

      const fullReply = answerBody;
      await streamTextChunks(res, fullReply);

      if (wantsVoiceReply && fullReply) {
        const audioBase64 = await synthesizeSpeechWav(ttsAi, fullReply, lang);
        if (audioBase64) {
          writeSse(res, { type: "audio", mimeType: "audio/wav", data: audioBase64 });
        }
      }

      writeSse(res, { type: "done", grounded: check.ok });
      res.end();
    } catch (err) {
      console.error("[Chat stream error]", err);
      const errMsg =
        lang === "en"
          ? "Sorry, an error occurred while retrieving the answer. Please try again."
          : lang === "de"
            ? "Entschuldigung, beim Abrufen der Antwort ist ein Fehler aufgetreten. Bitte versuchen Sie es erneut."
            : "عذراً، حصل خطأ أثناء استرجاع الإجابة. حاول تاني لو سمحت.";
      writeSse(res, { type: "meta", lang, hasEvidence: false, sources: [] });
      writeSse(res, { type: "delta", text: errMsg });
      writeSse(res, { type: "done" });
      res.end();
    }
  });

  if (process.env.NODE_ENV !== "production") {
    const { createServer: createViteServer } = await import("vite");
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: "spa",
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.join(__dirname, "dist");
    app.use(express.static(distDir));
    app.get("*", (_req: Request, res: Response) => {
      res.sendFile(path.join(distDir, "index.html"));
    });
  }

  app.listen(PORT, "0.0.0.0", () => {
    console.log(`[EBDA Advisor] Listening on http://0.0.0.0:${PORT}`);
  });
}

startServer();
