import { detectAxes } from "./axisIntent";
import type { AxisId, GateDecision } from "./types";

export const HARD_COVERAGE_FLOOR = 0.10;
export const TOPICLESS_COVERAGE_FLOOR = 0.35;

const OFF_TOPIC_MARKET_RE =
  /(?:سعر\s+(?:الدولار|كيلو|الذهب|السوق)|بكام\s+(?:كيلو|الدولار)|سوق\s+العبور|فيزا|تاشيره|تأشيرة|ماتش|الأهلي|الزمالك|برمجة|كود\s+بايثون|عاصمة|رئيس\s+أمريكا|نكتة|مكرونة|exchange\s+rate|visa|weather\s+in|wetter\s+in|football|crypto|bitcoin|programming|recipe)/i;

export function checkEvidenceGate(
  query: string,
  coverage: number,
  axes?: AxisId[],
  crops: string[] = []
): GateDecision {
  const detectedAxes = axes ?? detectAxes(query);

  if (detectedAxes.length === 0 && OFF_TOPIC_MARKET_RE.test(query)) {
    return {
      answerable: false,
      reason: "off-topic market or non-agronomic query",
      axes: detectedAxes,
      crops,
      coverage,
    };
  }

  if (crops.length > 0) {
    return {
      answerable: true,
      reason: detectedAxes.length > 0 ? "named crop and agronomic subject" : "named crop overview",
      axes: detectedAxes,
      crops,
      coverage,
    };
  }
  if (detectedAxes.length > 0) {
    return {
      answerable: true,
      reason: "agronomic or association subject",
      axes: detectedAxes,
      crops,
      coverage,
    };
  }
  if (coverage < TOPICLESS_COVERAGE_FLOOR) {
    return {
      answerable: false,
      reason: "no shared vocabulary or agronomic subject",
      axes: detectedAxes,
      crops,
      coverage,
    };
  }
  return {
    answerable: true,
    reason: "in domain",
    axes: detectedAxes,
    crops,
    coverage,
  };
}
