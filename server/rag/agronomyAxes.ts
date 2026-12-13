import type { AxisId } from "./types";

export interface AxisDefinition {
  id: AxisId;
  label: string;
  matchKeys: readonly string[];
}

export const AXES: readonly AxisDefinition[] = [
  {
    id: "post_harvest",
    label: "بعد الحصاد",
    matchKeys: ["بعد الحصاد", "ما بعد الحصاد", "معاملات بعد", "التخزين", "النقل", "التسويق"],
  },
  {
    id: "harvest",
    label: "الحصاد",
    matchKeys: ["طرق ومواعيد الحصاد", "مواعيد الحصاد", "الحصاد"],
  },
  {
    id: "pest_control",
    label: "المكافحة",
    matchKeys: ["الوقاية والمكافحة", "المكافحة", "الافات والامراض", "الآفات والأمراض", "الحشائش"],
  },
  {
    id: "fertilization",
    label: "التسميد",
    matchKeys: ["التسميد", "الكمبوست", "أماكن شراء", "اماكن شراء", "تغذية المحاصيل"],
  },
  {
    id: "irrigation",
    label: "الري",
    matchKeys: ["الري", "الاحتياجات المائية", "الملوحة"],
  },
  {
    id: "seeds",
    label: "البذور",
    matchKeys: [
      "البذور وتقاوي",
      "البذور والشتلات",
      "البذور",
      "الشتلات",
      "الممارسات الزراعية",
      "تحضير الارض",
      "تحضير الأرض",
    ],
  },
  {
    id: "environment",
    label: "البيئة",
    matchKeys: ["الاحتياجات البيئية", "نوع التربة", "الإضاءة", "الحرارة", "الرطوبة"],
  },
  {
    id: "overview",
    label: "نظرة عامة",
    matchKeys: ["القيمة الاقتصادية", "اهمية المحصول", "معلومات إضافية", "معلومات اضافية", "نوع المحصول", "نبذة"],
  },
];

export const GENERAL_AXIS_LABEL = "عام";
export const FAQ_AXIS_LABEL = "الأسئلة الشائعة";

const AXIS_BY_ID = new Map<AxisId, AxisDefinition>(AXES.map((a) => [a.id, a]));

export function axisForHeading(heading: string): AxisDefinition | null {
  const text = (heading || "").trim();
  if (!text) return null;
  let bestAxis: AxisDefinition | null = null;
  let bestLength = 0;
  for (const axis of AXES) {
    for (const key of axis.matchKeys) {
      if (key && text.includes(key) && key.length > bestLength) {
        bestAxis = axis;
        bestLength = key.length;
      }
    }
  }
  return bestAxis;
}

export function axisLabel(axisId: AxisId): string {
  const found = AXIS_BY_ID.get(axisId);
  if (found) return found.label;
  if (axisId === "general") return GENERAL_AXIS_LABEL;
  if (axisId === "faq") return FAQ_AXIS_LABEL;
  return axisId;
}
