"""Show the organic ceiling firing on a planted answer in each answer language.

Run it with no arguments. It prints, per language, the planted sentence, what the guard
found, and the answer that would go out instead.
"""
from __future__ import annotations

from python_backend import organic_guard

PLANTED = {
    "ar": "لو الإصابة شديدة استخدم اليوريا مع الرش بالكلوربيريفوس مرة كل أسبوع.",
    "en": "If the infestation is severe, apply urea and spray chlorpyrifos weekly.",
    "de": "Bei starkem Befall Harnstoff ausbringen und wöchentlich Chlorpyrifos spritzen.",
}

HITS = [{
    "crop": "الطماطم",
    "axis_label": "المكافحة",
    "source": "tomato.csv",
    "text": "التوتا أبسلوتا تُكافح بزيت النيم والصابون البوتاسي ومستحضرات الباسيلس، مع تعليق كروت الترايكوجراما.",
}]


def main() -> None:
    for language, answer in PLANTED.items():
        trips = organic_guard.find_banned(answer)
        print(f"[{language}] planted: {answer}")
        print(f"[{language}] trips:   {[t.as_dict() for t in trips]}")
        print(f"[{language}] organic: {organic_guard.is_organic(answer)}")
        replacement = organic_guard.fallback_answer(answer, HITS, language)
        print(f"[{language}] sent:    {replacement}\n")

    clean = "استخدم الكمبوست تام التحلل وشاي الكمبوست، وللمكافحة زيت النيم والصابون البوتاسي."
    print("clean organic answer trips:", organic_guard.find_banned(clean))
    negation = "ممنوع تماماً استخدام اليوريا أو أي سماد كيماوي في الزراعة العضوية."
    print("a sentence that forbids urea still trips:", [t.banned_id for t in organic_guard.find_banned(negation)])


if __name__ == "__main__":
    main()
