import { axisLabel } from "./agronomyAxes";
import { detectAxes } from "./axisIntent";
import { checkEvidenceGate } from "./evidenceGate";
import { LexicalIndex } from "./lexical";
import { editDistance, stripDefiniteArticle, tokenize } from "./textNormalize";
import type { AxisId, DocKind, GateDecision, KnowledgeChunk, LexicalHit, RetrievedChunk } from "./types";

const DOC_KIND_WEIGHTS_WITH_CROP: Record<DocKind, number> = {
  crop_axis: 1.0,
  guide: 0.96,
  faq: 0.96,
  record: 0.95,
  table_row: 0.85,
  document: 0.75,
  video: 0.82,
};

// When the farmer did NOT name a specific crop ("التسميد؟", "البياض الدقيقي في الخيار", "EoL"),
// general association guides, biocontrol protocols, and FAQs must lead instead of random single crops.
const DOC_KIND_WEIGHTS_NO_CROP: Record<DocKind, number> = {
  guide: 1.25,
  record: 1.22,
  faq: 1.18,
  crop_axis: 0.7,
  table_row: 0.72,
  video: 0.78,
  document: 0.85,
};

const AXIS_EXPANSION_TERMS: Record<AxisId, string> = {
  environment: "الاحتياجات البيئية التربة الضوء الحرارة الرطوبة",
  seeds: "البذور التقاوي الشتلات تحضير الأرض الزراعة",
  irrigation: "الري الاحتياجات المائية مياه السقي التنقيط الملوحة",
  fertilization: "التسميد سماد كمبوست فيرمي شاي الكمبوست عضوي حيوي",
  pest_control: "المكافحة الوقاية الآفات الأمراض الحشائش حيوي",
  harvest: "الحصاد مواعيد الحصاد طرق الحصاد النضج",
  post_harvest: "بعد الحصاد النقل التخزين التسويق اقتصاد المحبة ديميتر كربون",
  overview: "الجمعية المصرية للزراعة الحيوية ebda اقتصاد المحبة ديميتر عضوية حيوية القيمة الاقتصادية أهمية المحصول",
  general: "",
  faq: "الأسئلة الشائعة",
};

const AXIS_INTENT_BONUS = 0.032;
const CROP_INTENT_BONUS = 0.055;
const PARTIAL_CROP_BONUS = 0.014;
const RRF_K = 60;

export interface RetrievalResult {
  hits: RetrievedChunk[];
  gate: GateDecision;
  nearbyTopics: string[];
}

export class AgronomyRAGPipeline {
  public readonly chunks: KnowledgeChunk[];
  public readonly lexical: LexicalIndex;
  private readonly cropTokens: Array<{ crop: string; tokens: string[] }> = [];

  constructor(chunks: KnowledgeChunk[]) {
    this.chunks = chunks;
    this.lexical = new LexicalIndex(chunks);

    const uniqueCrops = Array.from(
      new Set(chunks.map((c) => (c.crop || "").trim()).filter(Boolean))
    );
    for (const crop of uniqueCrops) {
      const toks = tokenize(crop, false).map(stripDefiniteArticle);
      if (toks.length > 0) {
        this.cropTokens.push({ crop, tokens: toks });
      }
    }
  }

  public detectCrops(query: string): string[] {
    const queryTokens = tokenize(query, false).map(stripDefiniteArticle);
    if (queryTokens.length === 0) return [];

    const found: Array<{ span: number; crop: string }> = [];
    for (const { crop, tokens } of this.cropTokens) {
      const span = tokens.length;
      for (let start = 0; start <= queryTokens.length - span; start++) {
        let exact = true;
        for (let k = 0; k < span; k++) {
          if (queryTokens[start + k] !== tokens[k]) {
            exact = false;
            break;
          }
        }
        if (exact) {
          found.push({ span, crop });
          break;
        }
      }
    }

    // Typo tolerance (e.g. "الطمطام" -> "الطماطم") only when no exact crop matched
    if (found.length === 0) {
      for (const { crop, tokens } of this.cropTokens) {
        if (tokens.length !== 1) continue;
        const target = tokens[0];
        if (target.length < 4) continue;
        for (const qTok of queryTokens) {
          if (qTok.length < 4) continue;
          if (editDistance(qTok, target) <= 1) {
            found.push({ span: 1, crop });
            break;
          }
        }
      }
    }

    if (found.length === 0) return [];
    found.sort((a, b) => b.span - a.span);
    const longest = found[0].span;
    const kept: string[] = [];
    for (const { span, crop } of found) {
      if (
        span < longest &&
        found.some((other) => other.span > span && other.crop.includes(crop))
      ) {
        continue;
      }
      if (!kept.includes(crop)) kept.push(crop);
    }
    return kept;
  }

  public suggestNearbyTopics(query: string, detectedCrops: string[]): string[] {
    if (detectedCrops.length > 0) {
      const crop = detectedCrops[0];
      const axes = Array.from(
        new Set(
          this.chunks
            .filter((c) => c.crop === crop && c.axis_label)
            .map((c) => c.axis_label)
        )
      );
      if (axes.length > 0) {
        return [`${crop} (${axes.slice(0, 3).join("، ")})`];
      }
    }
    const q = query.toLowerCase();
    if (q.includes("سعر") || q.includes("دولار") || q.includes("بيع") || q.includes("تسويق")) {
      return ["تسويق المنتجات العضوية، شهادات الكربون، وشروط اقتصاد المحبة (EoL)"];
    }
    return ["برامج الري والتسميد العضوي، المكافحة الحيوية للآفات، وشروط اقتصاد المحبة (EoL)"];
  }

  public retrieve(query: string, topK = 5, minLexicalScore = 0.25): RetrievalResult {
    const cleanQuery = (query || "").trim();
    if (!cleanQuery) {
      return {
        hits: [],
        gate: { answerable: false, reason: "empty", axes: [], crops: [], coverage: 0 },
        nearbyTopics: this.suggestNearbyTopics("", []),
      };
    }

    const detectedCrops = this.detectCrops(cleanQuery);
    const detectedAxes = detectAxes(cleanQuery);

    // Expand dialect/typo queries cleanly using canonical crop + axis vocabulary for search scoring,
    // while computing coverage on the user's raw query (+ canonical crop/axis anchors when both detected).
    const baseCoverage = this.lexical.queryCoverage(cleanQuery);
    const gate = checkEvidenceGate(cleanQuery, baseCoverage, detectedAxes, detectedCrops);

    if (!gate.answerable) {
      return {
        hits: [],
        gate,
        nearbyTopics: this.suggestNearbyTopics(cleanQuery, detectedCrops),
      };
    }

    const expandedParts = [cleanQuery];
    if (detectedCrops.length > 0) {
      expandedParts.push(detectedCrops.join(" "));
    }
    for (const ax of detectedAxes) {
      if (AXIS_EXPANSION_TERMS[ax]) {
        expandedParts.push(AXIS_EXPANSION_TERMS[ax]);
      }
    }
    const searchQuery = expandedParts.join(" ");

    const pool = Math.max(topK * 5, 25);
    const intendedAxes = new Set<AxisId>(gate.axes);
    const intendedCrops = new Set<string>(detectedCrops);

    // 1. Crop-scoped lexical pass (when crop named)
    let cropHits: LexicalHit[] = [];
    if (intendedCrops.size > 0) {
      const cropIds = new Set(
        this.chunks
          .filter((c) => intendedCrops.has(c.crop))
          .map((c) => c.chunk_id)
      );
      if (cropIds.size > 0) {
        cropHits = this.lexical
          .search(searchQuery, pool, cropIds)
          .filter((h) => h.score >= minLexicalScore * 0.4);
      }
    }

    // 2. Global BM25 lexical pass
    const globalHits = this.lexical
      .search(searchQuery, pool)
      .filter((h) => h.score >= minLexicalScore);

    // 3. Axis-scoped guide/record/faq pass
    let axisScopedHits: LexicalHit[] = [];
    const intendedAxisLabels = Array.from(intendedAxes).map((ax) => axisLabel(ax));
    if (intendedAxes.size > 0) {
      const axisIds = new Set(
        this.chunks
          .filter((c) => {
            const matchesAxis =
              intendedAxes.has(c.axis) ||
              (intendedCrops.has(c.crop) &&
                intendedAxisLabels.some((lbl) => c.text.includes(lbl)));
            if (!matchesAxis) return false;
            return (
              intendedCrops.has(c.crop) ||
              c.doc_kind === "guide" ||
              c.doc_kind === "faq" ||
              c.doc_kind === "record"
            );
          })
          .map((c) => c.chunk_id)
      );
      if (axisIds.size > 0) {
        axisScopedHits = this.lexical
          .search(searchQuery, pool, axisIds)
          .filter((h) => h.score >= minLexicalScore * 0.4);
      }
    }

    const fused = new Map<string, RetrievedChunk>();
    const mergePass = (hitsList: typeof globalHits, weight: number) => {
      hitsList.forEach((hit, idx) => {
        const rank = idx + 1;
        const c = hit.chunk;
        const contrib = weight / (RRF_K + rank);
        const existing = fused.get(c.chunk_id);
        if (existing) {
          existing.score += contrib;
          existing.lexical_score = Math.max(existing.lexical_score, hit.score);
          return;
        }
        fused.set(c.chunk_id, {
          id: c.chunk_id,
          text: c.text,
          source: c.source,
          doc_kind: c.doc_kind,
          crop: c.crop,
          axis: c.axis,
          axis_label: c.axis_label,
          section: c.section,
          format: c.format,
          score: contrib,
          lexical_score: hit.score,
          video_url: c.video_url,
          video_title: c.video_title,
        });
      });
    };

    mergePass(cropHits, 1.35);
    mergePass(axisScopedHits, 1.28);
    mergePass(globalHits, 1.0);

    const kindWeights =
      intendedCrops.size > 0 ? DOC_KIND_WEIGHTS_WITH_CROP : DOC_KIND_WEIGHTS_NO_CROP;

    const axisLabelSet = new Set(
      Array.from(intendedAxes).map((ax) => axisLabel(ax))
    );

    for (const item of fused.values()) {
      item.score *= kindWeights[item.doc_kind] ?? 1.0;

      const matchesIntendedAxis =
        intendedAxes.size > 0 &&
        (intendedAxes.has(item.axis) ||
          Array.from(axisLabelSet).some((lbl) => item.text.includes(lbl)));

      if (intendedCrops.size > 0 && intendedCrops.has(item.crop)) {
        // Give full crop bonus when axis matches or no specific axis was requested;
        // otherwise give a modest bonus so an axis-matched general ToR guide beats off-axis crop cells.
        item.score +=
          intendedAxes.size === 0 || matchesIntendedAxis
            ? CROP_INTENT_BONUS
            : PARTIAL_CROP_BONUS;
      }
      if (matchesIntendedAxis) {
        item.score += AXIS_INTENT_BONUS;
      }
      item.score = Number(item.score.toFixed(6));
    }

    let results = Array.from(fused.values()).sort((a, b) => b.score - a.score);

    if (intendedCrops.size > 0) {
      results = results.filter(
        (item) => intendedCrops.has(item.crop) || item.crop === ""
      );
    }

    // Flexible fallback: when the query is genuinely agricultural / EBDA-related (gate.answerable)
    // but strict crop or score filters yielded nothing, fall back to general EBDA guides matching the detected axis.
    if (results.length === 0) {
      const guideIds = new Set(
        this.chunks
          .filter((c) => c.doc_kind === "guide" || c.doc_kind === "faq" || c.doc_kind === "record")
          .map((c) => c.chunk_id)
      );
      const fallbackHits = this.lexical.search(
        searchQuery || "الجمعية المصرية للزراعة الحيوية عضوية حيوي",
        topK,
        guideIds
      );
      if (fallbackHits.length > 0) {
        mergePass(fallbackHits, 1.0);
        results = Array.from(fused.values()).sort((a, b) => b.score - a.score);
      } else {
        const axisMatches = this.chunks.filter(
          (c) =>
            (c.doc_kind === "guide" || c.doc_kind === "faq") &&
            (intendedAxes.size === 0 || intendedAxes.has(c.axis) || c.axis === "overview")
        );
        const picked = (axisMatches.length > 0 ? axisMatches : this.chunks.filter((c) => c.doc_kind === "guide")).slice(0, topK);
        results = picked.map((c, idx) => ({
          id: c.chunk_id,
          text: c.text,
          source: c.source,
          doc_kind: c.doc_kind,
          crop: c.crop,
          axis: c.axis,
          axis_label: c.axis_label,
          section: c.section,
          format: c.format,
          score: Number((0.1 / (idx + 1)).toFixed(6)),
          lexical_score: 0.1,
          video_url: c.video_url,
          video_title: c.video_title,
        }));
      }
    }

    return {
      hits: results.slice(0, topK),
      gate,
      nearbyTopics: this.suggestNearbyTopics(cleanQuery, detectedCrops),
    };
  }

  public retrieveVideos(
    query: string,
    explicitCrops: string[] = [],
    limit = 3
  ): RetrievedChunk[] {
    const cleanQuery = (query || "").trim();
    const detectedCrops =
      explicitCrops.length > 0 ? explicitCrops : this.detectCrops(cleanQuery);
    const detectedAxes = detectAxes(cleanQuery);

    const expandedParts = [cleanQuery];
    if (detectedCrops.length > 0) expandedParts.push(detectedCrops.join(" "));
    for (const ax of detectedAxes) {
      if (AXIS_EXPANSION_TERMS[ax]) expandedParts.push(AXIS_EXPANSION_TERMS[ax]);
    }
    const searchQuery = expandedParts.join(" ").trim();

    const allVideoChunks = this.chunks.filter(
      (c) => c.doc_kind === "video" && Boolean(c.video_url)
    );
    if (allVideoChunks.length === 0) return [];

    const allVideoIds = new Set(allVideoChunks.map((c) => c.chunk_id));
    const cropSet = new Set(detectedCrops);

    let cropVideoHits: LexicalHit[] = [];
    if (cropSet.size > 0) {
      const cropVideoIds = new Set(
        allVideoChunks.filter((c) => cropSet.has(c.crop)).map((c) => c.chunk_id)
      );
      if (cropVideoIds.size > 0) {
        cropVideoHits = this.lexical.search(
          searchQuery || detectedCrops.join(" "),
          limit * 4,
          cropVideoIds
        );
        // If lexical query didn't overlap video title tokens directly, still include that crop's videos
        if (cropVideoHits.length === 0) {
          cropVideoHits = allVideoChunks
            .filter((c) => cropSet.has(c.crop))
            .slice(0, limit * 2)
            .map((chunk, idx) => ({
              chunk_id: chunk.chunk_id,
              score: Number((1.0 / (idx + 1)).toFixed(4)),
              chunk,
            }));
        }
      }
    }

    const globalVideoHits = searchQuery
      ? this.lexical.search(searchQuery, limit * 4, allVideoIds)
      : [];

    const axisSet = new Set(detectedAxes);
    const byUrl = new Map<string, RetrievedChunk>();
    const addHit = (hit: LexicalHit, bonus: number) => {
      const c = hit.chunk;
      const url = (c.video_url || "").trim();
      if (!url) return;
      let score = hit.score + bonus;
      if (cropSet.size > 0 && cropSet.has(c.crop)) score += 1.5;
      if (axisSet.size > 0 && axisSet.has(c.axis)) score += 0.6;
      const existing = byUrl.get(url);
      if (existing) {
        existing.score = Math.max(existing.score, Number(score.toFixed(6)));
        return;
      }
      byUrl.set(url, {
        id: c.chunk_id,
        text: c.text,
        source: c.source,
        doc_kind: c.doc_kind,
        crop: c.crop,
        axis: c.axis,
        axis_label: c.axis_label,
        section: c.section,
        format: c.format,
        score: Number(score.toFixed(6)),
        lexical_score: hit.score,
        video_url: c.video_url,
        video_title: c.video_title,
      });
    };

    cropVideoHits.forEach((h) => addHit(h, 0.8));
    globalVideoHits.forEach((h) => addHit(h, 0.1));

    return Array.from(byUrl.values())
      .sort((a, b) => b.score - a.score)
      .slice(0, limit);
  }
}
