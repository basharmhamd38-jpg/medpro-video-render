#!/usr/bin/env python3
"""ASR voice gate: transcribe the mix with faster-whisper and flag problems.

Checks, per the handover rules:
  * every medical term (scene.termAr + scene.terms[]) must be heard;
  * overall word-match percentage against the display text;
  * chopped/missing words are listed.
Any medical-term mismatch => exit code 2 (regenerate that scene), unless
--soft is given (report only). Final judgement is still the doctor's ear.

Usage:
    python3 verify_voice.py <script.json> [--mix data/mix.wav]
                            [--report data/voice-report.json]
                            [--model small] [--soft]
Defaults for --mix/--report are relative to the script's directory.
"""
import argparse
import json
import os
import re
import sys

DIACRITICS = re.compile(r"[ً-ٰٟ]")
PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def norm_tokens(text):
    """Normalize Arabic for comparison: strip diacritics, unify letter forms."""
    t = DIACRITICS.sub("", text or "")
    t = (t.replace("إ", "ا").replace("أ", "ا").replace("آ", "ا")
          .replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و")
          .replace("ئ", "ي").replace("ـ", ""))
    t = PUNCT.sub(" ", t)
    return [w for w in t.split() if w]


def _token_match(term_tok, heard_tok):
    """Match allowing attached Arabic prefixes ASR keeps: والرنين ~ الرنين,
    بالرنين ~ الرنين, رنين ~ الرنين."""
    if term_tok == heard_tok:
        return True
    variants = {term_tok}
    if term_tok.startswith("ال"):
        variants.add(term_tok[2:])
    for v in list(variants):
        variants |= {p + v for p in ("و", "ف", "ب", "ل", "وال", "بال", "لل")}
    return heard_tok in variants


def term_heard(term, heard_tokens):
    """A term counts as heard if all its tokens appear (in order, not
    necessarily contiguous — ASR often inserts a particle)."""
    toks = norm_tokens(term)
    if not toks:
        return True
    pos = 0
    for tok in heard_tokens:
        if pos < len(toks) and _token_match(toks[pos], tok):
            pos += 1
    if pos == len(toks):
        return True
    # Fallback: every token present somewhere (word order flipped by ASR).
    return all(any(_token_match(t, h) for h in heard_tokens) for t in toks)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("script", help="path to script JSON")
    ap.add_argument("--mix", default=None, help="mix wav (default <scriptdir>/data/mix.wav)")
    ap.add_argument("--report", default=None,
                    help="report path (default <scriptdir>/data/voice-report.json)")
    ap.add_argument("--model", default="small", help="faster-whisper model (default small)")
    ap.add_argument("--soft", action="store_true",
                    help="report only; never exit nonzero on term mismatch")
    args = ap.parse_args()

    script_path = os.path.abspath(args.script)
    script_dir = os.path.dirname(script_path)
    script = json.load(open(script_path, encoding="utf-8"))
    mix = args.mix or os.path.join(script_dir, "data", "mix.wav")
    report_path = args.report or os.path.join(script_dir, "data", "voice-report.json")
    if not os.path.exists(mix):
        raise SystemExit(f"mix not found: {mix} (run tts.py first)")

    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(mix, language="ar", vad_filter=True)
    heard = " ".join(s.text for s in segments).strip()
    heard_tokens = norm_tokens(heard)

    expected = " ".join(s.get("display", "") for s in script.get("scenes", []))
    exp_tokens = norm_tokens(expected)
    heard_set = set(heard_tokens)
    matched = sum(1 for w in exp_tokens if w in heard_set)
    missing_words = sorted({w for w in exp_tokens if w not in heard_set})

    term_results = []
    for i, scene in enumerate(script.get("scenes", [])):
        terms = []
        if scene.get("termAr"):
            terms.append(scene["termAr"])
        terms += scene.get("terms", []) or []
        for term in terms:
            term_results.append({
                "scene": i, "term": term,
                "heard": term_heard(term, heard_tokens),
            })
    missing_terms = [r for r in term_results if not r["heard"]]

    report = {
        "id": script.get("id", ""),
        "style": script.get("style", ""),
        "expected": expected,
        "heard": heard,
        "word_match_percent": round(100 * matched / max(len(exp_tokens), 1), 1),
        "missing_words": missing_words,
        "terms": term_results,
        "missing_terms": missing_terms,
        "gate": "PASS" if not missing_terms else "FAIL: medical term mismatch",
        "note": "Comparative metric only; final judgement is the doctor's ear.",
    }
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))

    if missing_terms and not args.soft:
        print(f"ASR GATE FAIL: {len(missing_terms)} medical term(s) not heard; "
              "regenerate those scenes (check diacritization in tts text).",
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
