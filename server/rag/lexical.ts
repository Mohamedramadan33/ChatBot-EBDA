import { tokenize } from "./textNormalize";
import type { KnowledgeChunk, LexicalHit } from "./types";

const BM25_K1 = 1.5;
const BM25_B = 0.75;
const FIELD_REPEAT = 2;

export class LexicalIndex {
  public readonly chunks: KnowledgeChunk[];
  public readonly nDocs: number;
  private readonly docLen: number[] = [];
  private readonly termFreq: Array<Map<string, number>> = [];
  private readonly docFreq = new Map<string, number>();
  private readonly avgLen: number;

  constructor(chunks: KnowledgeChunk[]) {
    this.chunks = chunks;
    this.nDocs = chunks.length;

    let totalLen = 0;
    for (const chunk of chunks) {
      const crop = (chunk.crop || "").trim();
      const axis = (chunk.axis_label || "").trim();
      const section = (chunk.section || "").trim();
      const indexedText = [
        Array(FIELD_REPEAT).fill(crop).join(" "),
        Array(FIELD_REPEAT).fill(axis).join(" "),
        section,
        chunk.text || "",
      ].join(" ");

      const tokens = tokenize(indexedText, true);
      const counts = new Map<string, number>();
      for (const tok of tokens) {
        counts.set(tok, (counts.get(tok) ?? 0) + 1);
      }
      this.docLen.push(tokens.length);
      this.termFreq.push(counts);
      totalLen += tokens.length;

      for (const tok of counts.keys()) {
        this.docFreq.set(tok, (this.docFreq.get(tok) ?? 0) + 1);
      }
    }

    this.avgLen = this.nDocs > 0 ? totalLen / this.nDocs : 0;
  }

  private idf(term: string): number {
    const df = this.docFreq.get(term) ?? 0;
    if (df === 0) return 0;
    return Math.log(1.0 + (this.nDocs - df + 0.5) / (df + 0.5));
  }

  public queryCoverage(query: string): number {
    const tokens = tokenize(query, true);
    if (tokens.length === 0) return 0;
    const maxIdf = this.nDocs > 0 ? Math.log(1.0 + (this.nDocs + 0.5) / 0.5) : 1.0;
    let total = 0;
    let matched = 0;
    for (const term of tokens) {
      const hasTerm = this.docFreq.has(term);
      const idf = hasTerm ? this.idf(term) : maxIdf;
      total += idf;
      if (hasTerm) {
        matched += idf;
      }
    }
    return total > 0 ? matched / total : 0;
  }

  public search(
    query: string,
    topK = 10,
    allowedIds?: Set<string> | null
  ): LexicalHit[] {
    const queryTokens = tokenize(query, true);
    if (queryTokens.length === 0 || this.nDocs === 0) return [];

    const uniqueTerms = Array.from(new Set(queryTokens));
    const scored: Array<{ score: number; idx: number }> = [];

    for (let idx = 0; idx < this.nDocs; idx++) {
      const chunk = this.chunks[idx];
      if (allowedIds && !allowedIds.has(chunk.chunk_id)) {
        continue;
      }
      const counts = this.termFreq[idx];
      const length = this.docLen[idx] || 1;
      let score = 0;
      for (const term of uniqueTerms) {
        const freq = counts.get(term) ?? 0;
        if (!freq) continue;
        const idf = this.idf(term);
        const denom = freq + BM25_K1 * (1 - BM25_B + (BM25_B * length) / (this.avgLen || 1));
        score += (idf * (freq * (BM25_K1 + 1))) / (denom || 1);
      }
      if (score > 0) {
        scored.push({ score, idx });
      }
    }

    scored.sort((a, b) => b.score - a.score);
    return scored.slice(0, topK).map(({ score, idx }) => ({
      chunk_id: this.chunks[idx].chunk_id,
      score: Number(score.toFixed(4)),
      chunk: this.chunks[idx],
    }));
  }
}
