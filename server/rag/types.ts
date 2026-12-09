export type AppLanguage = "ar" | "en" | "de";

export type AxisId =
  | "environment"
  | "seeds"
  | "irrigation"
  | "fertilization"
  | "pest_control"
  | "harvest"
  | "post_harvest"
  | "overview"
  | "general"
  | "faq";

export type DocKind =
  | "crop_axis"
  | "guide"
  | "faq"
  | "record"
  | "table_row"
  | "video"
  | "document";

export interface KnowledgeChunk {
  chunk_id: string;
  text: string;
  source: string;
  format: string;
  doc_kind: DocKind;
  source_type: string;
  crop: string;
  crop_type?: string;
  axis: AxisId;
  axis_label: string;
  section: string;
  video_url?: string;
  video_title?: string;
  video_topic?: string;
  video_duration?: string;
}

export interface LexicalHit {
  chunk_id: string;
  score: number;
  chunk: KnowledgeChunk;
}

export interface RetrievedChunk {
  id: string;
  text: string;
  source: string;
  doc_kind: DocKind;
  crop: string;
  axis: AxisId;
  axis_label: string;
  section: string;
  format: string;
  score: number;
  lexical_score: number;
  video_url?: string;
  video_title?: string;
}

export interface GateDecision {
  answerable: boolean;
  reason: string;
  axes: AxisId[];
  crops: string[];
  coverage: number;
}
