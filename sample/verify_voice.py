#!/usr/bin/env python3
"""ASR gate: transcribe the generated voice and diff against the script."""
import json, os, re, sys
from faster_whisper import WhisperModel

ROOT = os.path.dirname(os.path.abspath(__file__))
script = json.load(open(os.path.join(ROOT, "script.json"), encoding="utf-8"))
expected = " ".join(s["display"] for s in script["scenes"])

def norm(t):
    t = re.sub(r"[\u064b-\u0652]", "", t)
    t = re.sub(r"[^\w\s]", " ", t)
    return [w for w in t.split() if w]

model = WhisperModel("small", device="cpu", compute_type="int8")
segments, info = model.transcribe(os.path.join(ROOT, "data", "mix.wav"), language="ar")
heard = " ".join(s.text for s in segments).strip()
exp, got = norm(expected), norm(heard)
match = sum(1 for w in exp if w in got)
report = {
    "expected": expected,
    "heard": heard,
    "word_match_percent": round(100 * match / max(len(exp), 1), 1),
    "note": "Comparative metric only; final judgement is the doctor's ear on the sample.",
}
json.dump(report, open(os.path.join(ROOT, "data", "voice-report.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(json.dumps(report, ensure_ascii=False, indent=1))
