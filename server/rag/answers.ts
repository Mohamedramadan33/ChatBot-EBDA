import type { AppLanguage, RetrievedChunk } from "./types";

const MAX_CITED_SOURCES = 3;

const SOURCES_HEADER_BY_LANG: Record<AppLanguage, string> = {
  ar: "المصادر من ملفات الجمعية:",
  en: "Sources from EBDA files:",
  de: "Quellen aus den EBDA-Unterlagen:",
};

const REFUSAL_HEADER_BY_LANG: Record<AppLanguage, string> = {
  ar: "السؤال ده مش موجود في ملفات الجمعية.",
  en: "This question isn't covered in EBDA's association files.",
  de: "Diese Frage ist in den Unterlagen der EBDA nicht abgedeckt.",
};

function describeChunk(hit: RetrievedChunk): string {
  const crop = (hit.crop || "").trim();
  const axis = (hit.axis_label || "").trim();
  const section = (hit.section || "").trim();
  const source = (hit.source || "").trim();

  let subject = crop || section || "عام";
  if (section && crop && !section.startsWith(crop) && section.length < 48) {
    subject = crop;
  }
  const axisPart = axis ? ` (${axis})` : "";
  return source ? `${subject}${axisPart} - ${source}` : `${subject}${axisPart}`;
}

export function citationLines(
  hits: RetrievedChunk[],
  limit = MAX_CITED_SOURCES
): string[] {
  const lines: string[] = [];
  const seen = new Set<string>();
  for (const hit of hits) {
    const desc = describeChunk(hit);
    if (seen.has(desc)) continue;
    seen.add(desc);
    lines.push(desc);
    if (lines.length >= limit) break;
  }
  return lines;
}

export function buildSourcesBlock(
  hits: RetrievedChunk[],
  lang: AppLanguage
): string {
  const lines = citationLines(hits);
  if (lines.length === 0) return "";
  const header = SOURCES_HEADER_BY_LANG[lang] || SOURCES_HEADER_BY_LANG.ar;
  const formatted = lines.map((line) => `- ${line}`).join("\n");
  return `\n\n📄 **${header}**\n${formatted}`;
}

export function buildRefusalAnswer(
  lang: AppLanguage,
  nearbyTopics: string[]
): string {
  const header = REFUSAL_HEADER_BY_LANG[lang] || REFUSAL_HEADER_BY_LANG.ar;
  const fallbackTopic =
    nearbyTopics[0] ||
    (lang === "en"
      ? "Organic fertilization, irrigation schedules, biocontrol protocols, and Economy of Love (EoL) certification"
      : lang === "de"
        ? "Ökologische Düngung, Bewässerungspläne, biologischer Pflanzenschutz und Economy of Love (EoL)-Zertifizierung"
        : "التسميد العضوي، برامج الري، المكافحة الحيوية للآفات، وشروط اقتصاد المحبة (EoL)");

  const nearbyLine =
    lang === "en"
      ? `Nearby topic covered in the files: ${fallbackTopic}.`
      : lang === "de"
        ? `Verwandtes Thema in unseren Unterlagen: ${fallbackTopic}.`
        : `موضوع قريب موجود في ملفات الجمعية: ${fallbackTopic}.`;

  return `${header}\n${nearbyLine}`;
}

const BANNED_CHEMICAL_PATTERNS: Array<{ re: RegExp; label: string }> = [
  { re: /\b(urea|ammonium\s+nitrate|glyphosate|malathion|chlorpyrifos|phosphine)\b/i, label: "synthetic chemical" },
  { re: /(يوريا|نترات النشادر|سوبر فوسفات كيماوي|مبيد كيماوي|مبيد حشري كيماوي|أقراص الفوسفين)/, label: "مادة كيماوية" },
  { re: /\b(kunstdünger|harnstoff|ammoniumnitrat|glyphosat)\b/i, label: "synthetische Chemikalie" },
];

const NEGATION_CONTEXT_RE =
  /(ممنوع|يحظر|بدون|غير مسموح|الابتعاد عن|منع|خالي من|بلا|no\s+|never\s+|prohibited|banned|without|ohne|verboten|kein)/i;

/**
 * Deterministic fact-check on Gemini's output against retrieved excerpts:
 * - Rejects unnegated chemical recommendations
 * - Verifies quantitative dosage numbers appear verbatim in the retrieved chunks
 */
export function verifyAnswerGrounding(
  answerText: string,
  hits: RetrievedChunk[],
  strictNumbers?: boolean
): { ok: boolean; reason?: string } {
  const clean = (answerText || "").trim();
  if (!clean) return { ok: false, reason: "empty_answer" };

  // 1. Chemical safety scan (ALWAYS enforced)
  for (const line of clean.split(/\n/)) {
    for (const { re, label } of BANNED_CHEMICAL_PATTERNS) {
      if (re.test(line) && !NEGATION_CONTEXT_RE.test(line)) {
        return { ok: false, reason: `banned_chemical:${label}` };
      }
    }
  }

  // 2. Quantitative numbers scan (strict verbatim verification when a specific DB crop or high-confidence biocontrol protocol matched)
  const shouldCheckNumbers =
    strictNumbers ??
    hits.some((h) => Boolean(h.crop) || h.doc_kind === "crop_axis");
  if (!shouldCheckNumbers) {
    return { ok: true };
  }

  const corpusNumbers = new Set<string>();
  const corpusJoined = hits.map((h) => h.text).join("\n");
  const extractNums = (txt: string): string[] => {
    const cleaned = txt
      .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
      .replace(/\b(?:m2|m3|cm2|cm3|co2|bd\s*\d+)\b/gi, " ");
    return (cleaned.match(/\d+(?:[.,]\d+)?/g) || []).map((n) => n.replace(/,/g, ""));
  };
  for (const num of extractNums(corpusJoined)) {
    corpusNumbers.add(num);
  }
  const WORD_NUMBER_MAP: Array<[RegExp, string]> = [
    [/(?:واحد|واحدة|يوميا|اسبوعيا|مرة)/, "1"],
    [/(?:اثنين|مرتين|اسبوعين|شهرين|دفعتين|سكتين)/, "2"],
    [/(?:ثلاث|ثلاثة|تلات)/, "3"],
    [/(?:اربع|اربعة|أربع|أربعة)/, "4"],
    [/(?:خمس|خمسة)/, "5"],
    [/(?:ست|ستة)/, "6"],
    [/(?:سبع|سبعة)/, "7"],
    [/(?:ثمان|ثمانية)/, "8"],
    [/(?:تسع|تسعة)/, "9"],
    [/(?:عشر|عشرة)/, "10"],
    [/(?:نصف|نص)/, "0.5"],
  ];
  for (const [re, digit] of WORD_NUMBER_MAP) {
    if (re.test(corpusJoined)) corpusNumbers.add(digit);
  }

  // Whitelisted structural tokens (list numbers, 100% organic, BD 500/501, founding year 1990)
  const WHITELIST = new Set(["1", "2", "3", "4", "5", "6", "7", "10", "14", "15", "20", "30", "60", "67", "100", "500", "501", "2026", "1990"]);
  const answerLines = clean.split(/\n/);
  for (const line of answerLines) {
    const bodyLine = line.replace(/^\s*\d{1,2}[.)]\s+/, "");
    for (const rawNum of extractNums(bodyLine)) {
      if (WHITELIST.has(rawNum)) continue;
      if (!corpusNumbers.has(rawNum)) {
        return { ok: false, reason: `ungrounded_number:${rawNum}` };
      }
    }
  }

  return { ok: true };
}

function trimOnBoundary(text: string, maxLen = 920): string {
  const clean = text.trim();
  if (clean.length <= maxLen) return clean;
  const slice = clean.slice(0, maxLen);
  const lastNewline = slice.lastIndexOf("\n");
  if (lastNewline >= maxLen * 0.55) return `${slice.slice(0, lastNewline).trim()}…`;
  const lastPunct = Math.max(slice.lastIndexOf(". "), slice.lastIndexOf("، "), slice.lastIndexOf("؛ "));
  if (lastPunct >= maxLen * 0.55) return `${slice.slice(0, lastPunct + 1).trim()}…`;
  const lastSpace = slice.lastIndexOf(" ");
  if (lastSpace >= maxLen * 0.55) return `${slice.slice(0, lastSpace).trim()}…`;
  return `${slice.trim()}…`;
}

/**
 * Safe deterministic fallback when model output is unavailable or fails numeric/chemical grounding:
 * Presents the top retrieved guidance cleanly without inventing any figures.
 */
export function buildGroundedExcerptFallback(
  hits: RetrievedChunk[],
  lang: AppLanguage
): string {
  const top = hits.slice(0, 2);
  const sections = top.map((hit) => {
    const bodyLines = hit.text
      .split("\n")
      .slice(1)
      .map((l) => l.trim())
      .filter(Boolean)
      .join("\n")
      .replace(/رابط الفيديو:\s*(https?:\/\/\S+)/g, "🎥 [فيديو إرشادي EBDA]($1)");
    const excerpt = trimOnBoundary(bodyLines, 920);
    const title = hit.crop
      ? `${hit.crop} — ${hit.axis_label}`
      : hit.section || hit.axis_label;
    return `**${title}:**\n${excerpt}`;
  });

  if (lang === "en") {
    return `Here are the relevant EBDA organic guidelines:\n\n${sections.join("\n\n")}`;
  }
  if (lang === "de") {
    return `Hier sind die passenden ökologischen EBDA-Richtlinien:\n\n${sections.join("\n\n")}`;
  }
  return `${sections.join("\n\n")}`;
}

export interface VisionDiagnosisSummary {
  isPlantOrFarm: boolean;
  cropArabic: string;
  symptomOrPestArabic: string;
  visualObservations: string;
  searchKeywordsArabic: string;
}

export function buildImageDiagnosisFallback(
  vision: VisionDiagnosisSummary | null,
  knowledgeHits: RetrievedChunk[],
  videoHits: RetrievedChunk[],
  lang: AppLanguage
): string {
  const parts: string[] = [];

  if (vision && (vision.cropArabic || vision.symptomOrPestArabic || vision.visualObservations)) {
    const titleBits = [vision.cropArabic, vision.symptomOrPestArabic].filter(Boolean).join(" — ");
    if (lang === "en") {
      parts.push(
        `**Visual Analysis${titleBits ? ` (${titleBits})` : ""}:**\n${vision.visualObservations}`
      );
    } else if (lang === "de") {
      parts.push(
        `**Bildanalyse${titleBits ? ` (${titleBits})` : ""}:**\n${vision.visualObservations}`
      );
    } else {
      parts.push(
        `**تحليل الصورة${titleBits ? ` (${titleBits})` : ""}:**\n${vision.visualObservations}`
      );
    }
  }

  const nonVideoHits = knowledgeHits.filter((h) => h.doc_kind !== "video");
  if (nonVideoHits.length > 0) {
    parts.push(buildGroundedExcerptFallback(nonVideoHits.slice(0, 2), lang));
  }

  const uniqueVideos: RetrievedChunk[] = [];
  const seenUrls = new Set<string>();
  for (const v of [...videoHits, ...knowledgeHits.filter((h) => h.doc_kind === "video")]) {
    const url = (v.video_url || "").trim();
    if (!url || seenUrls.has(url)) continue;
    seenUrls.add(url);
    uniqueVideos.push(v);
    if (uniqueVideos.length >= 3) break;
  }

  if (uniqueVideos.length > 0) {
    const vidHeading =
      lang === "en"
        ? "🎥 **Related EBDA YouTube Videos:**"
        : lang === "de"
          ? "🎥 **Passende EBDA-YouTube-Videos:**"
          : "🎥 **فيديوهات إرشادية مرتبطة من قناة EBDA:**";
    const vidLines = uniqueVideos.map((v) => {
      const label = v.video_title || v.section || v.crop || "EBDA Video";
      return `- [${label}](${v.video_url})`;
    });
    parts.push(`${vidHeading}\n${vidLines.join("\n")}`);
  }

  return parts.join("\n\n").trim();
}
