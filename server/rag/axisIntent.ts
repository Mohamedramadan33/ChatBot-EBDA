import { normalizeForMatch, stripDefiniteArticle, tokenize } from "./textNormalize";
import type { AxisId } from "./types";

const AXIS_INTENT_TERMS: Record<
  Exclude<AxisId, "general" | "faq">,
  readonly string[]
> = {
  overview: [
    "ebda", "ايبدا", "الجمعية", "جمعية", "الجمعية المصرية للزراعة الحيوية",
    "اقتصاد المحبة", "محبة", "eol", "ديميتر", "demeter", "بيوديناميك", "biodynamic",
    "شهادة", "شهادات", "الكربون", "كربون", "تسجيل", "تدريب", "تدريبات", "سيكم", "sekem",
    "عائد", "إنتاج", "أرباح", "association", "certification", "verein", "zertifizierung",
  ],
  environment: [
    "تربة", "التربة", "ضوء", "اضاءة", "إضاءة", "حرارة", "رطوبة", "بيئة", "مناخ", "جو",
    "شمس", "ظل", "صقيع", "برد", "ph", "soil", "climate", "boden", "klima",
  ],
  seeds: [
    "بذور", "تقاوي", "شتلات", "مشتل", "تحضير الارض", "تحضير الأرض", "زراعة البذور",
    "كمية التقاوي", "مواعيد الزراعة", "ميعاد الزراعة", "صواني", "زراعة", "بيتزرع",
    "بتتزرع", "ازرع", "أزرع", "زرع", "شتلة", "بذر", "seeds", "sowing", "plant", "planting", "saatgut",
  ],
  irrigation: [
    "ري", "الري", "سقاية", "سقايه", "بيتسقى", "بتتسقى", "بيتسقي", "بتتسقي", "مياه",
    "مية", "ماية", "مايه", "ملوحة", "تنقيط", "رش", "احتياجات مائية", "كمية الماية",
    "السقي", "سقي", "ريه", "تروى", "بتروى", "الغمر", "المحاياة", "محاياه", "اسقي", "تسقى",
    "عطش", "تعطيش", "صرف", "irrigation", "water", "bewasserung", "bewässerung",
  ],
  fertilization: [
    "تسميد", "سماد", "أسمدة", "اسمدة", "كمبوست", "كومبوست", "فيرمي", "شاي الكمبوست",
    "تغذية", "عناصر غذائية", "عناصر", "نيتروجين", "فوسفات", "بوتاسيوم", "حديد", "زنك",
    "كالسيوم", "مغنيسيوم", "مخصبات", "بيتسمد", "بتتسمد", "سمد", "أسمد", "اسمد", "تسمد",
    "تزهير", "عقد", "تحجيم", "جركان", "جركانات", "فلسبار",
    "fertilizer", "fertilise", "fertilize", "compost", "dungung", "düngung", "dunge",
  ],
  pest_control: [
    "مكافحة", "مكافحه", "آفة", "افة", "آفات", "افات", "مرض", "امراض", "أمراض",
    "حشائش", "حشرة", "حشرات", "ديدان", "فطري", "بياض", "دقيقي", "زغبي", "تربس",
    "ذبابة", "تعفن", "أعفان", "اعفان", "وقاية", "بتصيبه", "يصيبها", "نكافحها",
    "كافح", "اكافح", "مبيد", "إصابة", "اصابة", "حشرة المن", "حشرات المن", "عنكبوت", "توتا", "ندوة",
    "اصفرار", "مصفر", "مصفره", "ورق", "ورقها", "اوراق", "أوراق", "ذبول", "دبلان", "تساقط", "علاج", "اعالج",
    "pest", "mildew", "disease", "yellowing", "leaves", "schadling", "mehltau", "krankheit",
  ],
  harvest: [
    "حصاد", "بيتحصد", "بتتحصد", "موعد الحصاد", "مواعيد الحصاد", "جمع المحصول",
    "الحصاد", "أحصد", "احصد", "إمتي", "امتي", "بحصد", "نضج", "harvest", "ernte",
  ],
  post_harvest: [
    "تخزين", "نقل", "تسويق", "بعد الحصاد", "تصنيع", "تجفيف", "فرز", "تدريج",
    "تعليب", "تشغيل", "بيتخزن", "بتتخزن", "بيتنقل", "بيتجفف", "بيتحفظ", "التجفيف",
    "اقتصاد المحبة", "ديميتر", "شهادات الكربون", "الكربون", "كربون", "شهادة", "شروط",
    "eol", "demeter", "carbon", "marketing", "storage", "lagerung",
  ],
};

interface CandidateTerm {
  term: string;
  bare: string;
  axis: AxisId;
  isPhrase: boolean;
}

const CANDIDATES: CandidateTerm[] = (() => {
  const list: CandidateTerm[] = [];
  for (const [axis, terms] of Object.entries(AXIS_INTENT_TERMS) as Array<[AxisId, readonly string[]]>) {
    for (const rawTerm of terms) {
      const term = normalizeForMatch(rawTerm);
      if (!term) continue;
      list.push({
        term,
        bare: stripDefiniteArticle(term),
        axis,
        isPhrase: term.includes(" "),
      });
    }
  }
  list.sort((a, b) => b.term.length - a.term.length);
  return list;
})();

export function detectAxes(text: string): AxisId[] {
  const tokens = tokenize(text || "", false);
  if (tokens.length === 0) return [];

  const consumed = new Set<number>();
  const hits = new Map<AxisId, number>();

  for (const cand of CANDIDATES) {
    const termTokens = cand.term.split(" ");
    const span = termTokens.length;
    if (cand.isPhrase) {
      for (let start = 0; start <= tokens.length - span; start++) {
        let overlaps = false;
        for (let k = start; k < start + span; k++) {
          if (consumed.has(k)) {
            overlaps = true;
            break;
          }
        }
        if (overlaps) continue;
        const windowMatches = termTokens.every((t, offset) => tokens[start + offset] === t);
        if (windowMatches) {
          for (let k = start; k < start + span; k++) consumed.add(k);
          hits.set(cand.axis, (hits.get(cand.axis) ?? 0) + 1);
          break;
        }
      }
      continue;
    }

    for (let i = 0; i < tokens.length; i++) {
      if (consumed.has(i)) continue;
      const tok = tokens[i];
      if (tok === cand.term || stripDefiniteArticle(tok) === cand.bare) {
        consumed.add(i);
        hits.set(cand.axis, (hits.get(cand.axis) ?? 0) + 1);
        break;
      }
    }
  }

  if (hits.size === 0) {
    const GENERAL_FARMING_TERMS = new Set([
      "زراعه", "زراعي", "زراعيه", "زراعيا", "عضوي", "عضويه", "عضويا", "حيوي", "حيويه", "حيويا",
      "اورجانيك", "مزرعه", "مزارع", "محصول", "محاصيل", "نبات", "نباتات", "شجره", "اشجار", "فدان", "موسم",
      "organic", "farming", "agriculture", "farm", "crop", "tree", "okologisch", "landbau", "bio", "bauernhof",
    ]);
    if (tokens.some((tok) => GENERAL_FARMING_TERMS.has(tok) || GENERAL_FARMING_TERMS.has(stripDefiniteArticle(tok)))) {
      return ["overview"];
    }
  }

  return Array.from(hits.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([axis]) => axis);
}
