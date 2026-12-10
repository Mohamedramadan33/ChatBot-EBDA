"""Make one voice sample in each language and read it back to check it is intelligible.

Needs a Gemini API key (free tier is enough):

    GEMINI_API_KEY=... python3 sample_voices.py --out ./samples

For each of Arabic, English and German it writes `<out>/sample-<lang>.ogg` (the exact file a
farmer would receive on WhatsApp), prints its size and duration, then sends it back through
the model as audio input and prints the transcript. If the transcript matches the sentence,
the voice is clear enough to be understood; if it comes back empty or in the wrong language,
that language is not usable and should be reported as such.

Auditioning is a listening decision, so the files are written for a person to play. The
transcript check is only there to catch the case where a voice is technically present and
practically useless.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SENTENCE = {
    "ar": "التوتا أبسلوتا أخطر آفة على الطماطم. العلاج العضوي زيت نيم مع صابون بوتاسي، وكبسولة باسيلس كل خمسة أيام.",
    "en": "Tuta absoluta is the worst tomato pest. The organic treatment is neem oil with potassium soap, and Bacillus every five days.",
    "de": "Tuta absoluta ist der schlimmste Tomatenschädling. Die organische Behandlung ist Neemöl mit Kaliseife und Bacillus alle fünf Tage.",
}


def duration_seconds(path: Path) -> float:
    """Length of the audio, measured with the same ffmpeg that made it."""
    from python_backend import tts

    exe = tts.ffmpeg_path()
    if not exe:
        return 0.0
    result = subprocess.run(
        [exe, "-hide_banner", "-i", str(path)], capture_output=True, text=True
    )
    for line in result.stderr.splitlines():
        if "Duration:" in line:
            stamp = line.split("Duration:")[1].split(",")[0].strip()
            hours, minutes, seconds = stamp.split(":")
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return 0.0


async def transcribe_back(path: Path, mime: str = "audio/ogg") -> str:
    """Ask the model what the sample says, in the sample's own language."""
    from google import genai
    from google.genai import types

    from python_backend import media
    from python_backend.config import settings

    client = genai.Client(api_key=settings.gemini_api_key)
    part = types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)
    prompt = types.Part.from_text(text=media.TRANSCRIBE_PROMPT)
    response = await asyncio.to_thread(
        client.models.generate_content,
        model=settings.generation_model,
        contents=[types.Content(role="user", parts=[part, prompt])],
    )
    return (response.text or "").strip()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="samples", help="folder for the samples")
    parser.add_argument("--languages", default="ar,en,de")
    parser.add_argument("--no-check", action="store_true", help="write the files, skip the read-back")
    args = parser.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        print("GEMINI_API_KEY is not set, so there is nothing to synthesise with.", file=sys.stderr)
        return 2

    from python_backend import tts

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures = 0
    for language in [item.strip() for item in args.languages.split(",") if item.strip()]:
        text = SENTENCE.get(language)
        if not text:
            continue
        print(f"\n== {language}  (voice: {tts.VOICE.get(language, '?')}, model: {tts.DEFAULT_MODEL})")
        audio = await tts.synthesize(text, language=language)
        if not audio:
            print("   FAILED: no audio came back (key, quota, model name, or ffmpeg missing)")
            failures += 1
            continue
        target = out / f"sample-{language}.ogg"
        target.write_bytes(audio)
        print(f"   wrote {target}  {len(audio) // 1024} KB  {duration_seconds(target):.1f}s")
        if args.no_check:
            continue
        try:
            heard = await transcribe_back(target)
        except Exception as exc:
            print(f"   could not read it back: {exc}")
            continue
        print(f"   heard: {heard[:200]}")
        if not heard:
            print("   FAILED: the sample came back silent to the model")
            failures += 1

    print("\nPlay the files before deciding. A voice that reads back correctly can still sound bad.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))