const TASHKEEL_RE = /[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]/g;
const TATWEEL_RE = /\u0640/g;
const NON_WORD_RE = /[^0-9A-Za-z_\u0621-\u064A]+/g;

const DIGIT_MAP: Record<string, string> = {
  "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
  "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
  "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
  "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
};

const CHAR_MAP: Record<string, string> = {
  "أ": "ا",
  "إ": "ا",
  "آ": "ا",
  "ٱ": "ا",
  "ى": "ي",
  "ئ": "ي",
  "ؤ": "و",
  "ة": "ه",
  "ä": "a",
  "ö": "o",
  "ü": "u",
  "Ä": "a",
  "Ö": "o",
  "Ü": "u",
};

const STOPWORDS = new Set<string>([
  "في", "من", "علي", "عن", "الي", "و", "او", "ان", "التي", "اللي",
  "هو", "هي", "ده", "دي", "دا", "ايه", "ازاي", "كام", "هل", "ما", "ماذا",
  "لو", "مع", "بعد", "قبل", "كل", "بس", "يعني", "عشان", "علشان", "كان", "كانت", "يكون",
  "افضل", "احسن", "كيفيه", "ماهو", "ماهي", "ممكن",
  "عايز", "عايزه", "عاوز", "عاوزه", "اعرف", "نعرف", "قولي", "تقولي", "قلي",
  "كلمني", "حدثني", "اشرح", "اشرحلي", "فهمني", "تفاصيل", "معلومات", "نبذه",
  "حاجه", "محتاج", "محتاجه", "عندي", "سمحت", "منفضلك", "فضلك",
  "عنها", "عنه", "عنهم", "تقدر", "نقدر", "ياريت", "الرجاء", "ينفع", "موضوع", "بخصوص", "حول",
  "the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "for", "what", "how", "do", "i",
  "tell", "about", "explain", "know", "want", "please", "info", "information", "details", "can", "you", "me", "give",
  "der", "die", "das", "und", "oder", "wie", "was", "ich", "fur", "mit", "von", "zu",
  "erklare", "erklaren", "mochte", "wissen", "bitte", "uber", "mir", "kannst", "sie", "etwas", "ein", "eine",
]);

export function normalizeArabic(text: string): string {
  if (!text) return "";
  let out = text.replace(/[٠-٩۰-۹]/g, (ch) => DIGIT_MAP[ch] ?? ch);
  out = out.replace(TASHKEEL_RE, "").replace(TATWEEL_RE, "").replace(/ß/g, "ss");
  let mapped = "";
  for (let i = 0; i < out.length; i++) {
    const ch = out[i];
    mapped += CHAR_MAP[ch] ?? ch;
  }
  return mapped;
}

export function stripDefiniteArticle(token: string): string {
  if (token.length > 4 && token.startsWith("لل")) {
    return token.slice(2);
  }
  if (token.length > 5 && /^(وال|بال|كال|فال)/.test(token)) {
    return token.slice(3);
  }
  if (token.length > 4 && token.startsWith("ال")) {
    return token.slice(2);
  }
  return token;
}

export function tokenize(text: string, dropStopwords = true): string[] {
  const normalized = normalizeArabic(text).toLowerCase();
  const rawTokens = normalized.split(NON_WORD_RE).filter(Boolean);
  const kept: string[] = [];
  for (const token of rawTokens) {
    if (token.length === 1 && !/^\d+$/.test(token)) {
      continue;
    }
    if (dropStopwords && STOPWORDS.has(token)) {
      continue;
    }
    kept.push(stripDefiniteArticle(token));
  }
  return kept;
}

export function normalizeForMatch(text: string): string {
  return tokenize(text, false).join(" ");
}

/**
 * Bounded Damerau-Levenshtein distance (max 2) for forgiving minor Arabic/typo misspellings
 * such as "الطمطام" -> "الطماطم" or "الخيارر" -> "الخيار".
 */
export function editDistance(a: string, b: string): number {
  const m = a.length;
  const n = b.length;
  if (Math.abs(m - n) > 2) return 3;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = 0; i <= m; i++) dp[i][0] = i;
  for (let j = 0; j <= n; j++) dp[0][j] = j;
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let val = Math.min(
        dp[i - 1][j] + 1,
        dp[i][j - 1] + 1,
        dp[i - 1][j - 1] + cost
      );
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
        val = Math.min(val, dp[i - 2][j - 2] + cost);
      }
      dp[i][j] = val;
    }
  }
  return dp[m][n];
}
