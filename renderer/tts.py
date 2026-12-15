#!/usr/bin/env python3
"""Med Pro generic Arabic voiceover: free edge-tts, diversified cast.

One utterance per scene (never line-by-line chopping), WordBoundary timings,
0.45 s gaps (0.65 s on speaker change), 0.45 s lead, 0.9 s outro,
loudness-normalized mix (-16 LUFS).

Usage:
    python3 tts.py <script.json> [--out DIR]

Script scene fields: display, tts (diacritized medical terms), role?, voice?,
rate?, pitch?, speaker?, termAr?, termEn?, visual?, emotion?
Role map (free at thousand-video scale; chef/زقزوق pattern: calm low doctor,
high playful character, moderate rates, longer pauses):
    doctor     ar-SA-HamedNeural   +22% -2Hz   (دكتور ميدبرو, calm/low)
    narrator-m ar-EG-ShakirNeural  +25% -3Hz
    narrator-f ar-EG-SalmaNeural   +25% +0Hz
    patient-f  ar-SA-ZariyahNeural +25% +0Hz   (alt ar-AE-FatimaNeural)
    patient-m  ar-AE-HamdanNeural  +25% +0Hz
    playful    ar-EG-ShakirNeural  +35% +15Hz  (زقزوق, high/energetic)
    second-f   ar-LB-LaylaNeural   +28% +0Hz
    second-m   ar-AE-HamdanNeural  +28% +5Hz
Per-scene voice/rate/pitch override the role defaults.
Outputs in <out>/data/: sceneN.mp3/.wav, mix.wav, timings.json
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys

import edge_tts

ALLOWED_VOICES = {
    "ar-EG-SalmaNeural", "ar-SA-HamedNeural", "ar-EG-ShakirNeural",
    "ar-SA-ZariyahNeural", "ar-AE-HamdanNeural", "ar-AE-FatimaNeural",
    "ar-LB-LaylaNeural",
}
# role -> (voice, rate, pitch)
ROLE_MAP = {
    "doctor": ("ar-SA-HamedNeural", "+22%", "-2Hz"),
    "narrator-m": ("ar-EG-ShakirNeural", "+25%", "-3Hz"),
    "narrator-f": ("ar-EG-SalmaNeural", "+25%", "+0Hz"),
    "patient-f": ("ar-SA-ZariyahNeural", "+25%", "+0Hz"),
    "patient-m": ("ar-AE-HamdanNeural", "+25%", "+0Hz"),
    "playful": ("ar-EG-ShakirNeural", "+35%", "+15Hz"),
    "second-f": ("ar-LB-LaylaNeural", "+28%", "+0Hz"),
    "second-m": ("ar-AE-HamdanNeural", "+28%", "+5Hz"),
    # legacy speaker keys
    "narrator": ("ar-EG-ShakirNeural", "+25%", "-3Hz"),
    "patient": ("ar-SA-ZariyahNeural", "+25%", "+0Hz"),
    "patient-female": ("ar-SA-ZariyahNeural", "+25%", "+0Hz"),
    "patient-male": ("ar-AE-HamdanNeural", "+25%", "+0Hz"),
    "second": ("ar-LB-LaylaNeural", "+28%", "+0Hz"),
}
SPEAKER_VOICE = {k: v[0] for k, v in ROLE_MAP.items()}
GAP = 0.45
GAP_SPEAKER_CHANGE = 0.65
LEAD = 0.45
OUTRO = 0.9
RATE_RE = re.compile(r"^[+-]\d{1,3}%$")
PITCH_RE = re.compile(r"^[+-]\d{1,3}Hz$")


def probe_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", path], text=True)
    return float(json.loads(out)["format"]["duration"])


def scene_role(scene):
    return scene.get("role") or scene.get("speaker", "")


def role_defaults(scene):
    return ROLE_MAP.get(scene_role(scene), ROLE_MAP["doctor"])


def scene_voice(scene, idx):
    voice = scene.get("voice") or role_defaults(scene)[0]
    if voice not in ALLOWED_VOICES:
        raise SystemExit(
            f"scene {idx}: voice {voice!r} not allowed; "
            f"use one of {sorted(ALLOWED_VOICES)} (free diversified cast)")
    return voice


def scene_rate(scene, script, idx):
    rate = scene.get("rate") or script.get("rate") or role_defaults(scene)[1]
    if not RATE_RE.match(rate):
        raise SystemExit(f"scene {idx}: bad rate {rate!r} (expected like '+35%')")
    return rate


def scene_pitch(scene, idx):
    pitch = scene.get("pitch") or role_defaults(scene)[2]
    if pitch == "0Hz":
        pitch = "+0Hz"
    if not PITCH_RE.match(pitch):
        raise SystemExit(f"scene {idx}: bad pitch {pitch!r} (expected like '+0Hz')")
    return pitch


async def synth(scene, idx, data_dir, script):
    """Synthesize one scene as a single utterance; retry transient failures."""
    mp3 = os.path.join(data_dir, f"scene{idx}.mp3")
    last_err = None
    for attempt in range(3):
        words = []
        try:
            comm = edge_tts.Communicate(
                scene["tts"], scene_voice(scene, idx),
                rate=scene_rate(scene, script, idx),
                pitch=scene_pitch(scene, idx),
                boundary="WordBoundary")
            with open(mp3, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        words.append({
                            "text": chunk["text"],
                            "start": chunk["offset"] / 1e7,
                            "end": (chunk["offset"] + chunk["duration"]) / 1e7,
                        })
            if not words:
                raise RuntimeError("no WordBoundary events")
            if os.path.getsize(mp3) == 0:
                raise RuntimeError("empty audio")
            return mp3, words
        except Exception as err:  # noqa: BLE001 - retry then surface
            last_err = err
            print(f"scene {idx}: attempt {attempt + 1} failed: {err}", file=sys.stderr)
            await asyncio.sleep(2 * (attempt + 1))
    raise RuntimeError(f"scene {idx}: TTS failed after 3 attempts: {last_err}")


async def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("script", help="path to script JSON")
    ap.add_argument("--out", default=None,
                    help="output root (default: directory of the script)")
    args = ap.parse_args()

    script_path = os.path.abspath(args.script)
    script = json.load(open(script_path, encoding="utf-8"))
    scenes = script.get("scenes") or []
    if not scenes:
        raise SystemExit("script has no scenes")
    for i, s in enumerate(scenes):
        for field in ("display", "tts"):
            if not s.get(field):
                raise SystemExit(f"scene {i}: missing {field!r}")

    out_root = os.path.abspath(args.out) if args.out else os.path.dirname(script_path)
    data_dir = os.path.join(out_root, "data")
    os.makedirs(data_dir, exist_ok=True)

    timings = {
        "id": script.get("id", ""),
        "title": script.get("title", ""),
        "style": script.get("style", "inside-out"),
        "series": script.get("series", "أفكار طبية غريبة"),
        "reference": script.get("reference", ""),
        "gap": GAP, "gapSpeakerChange": GAP_SPEAKER_CHANGE,
        "lead": LEAD, "outro": OUTRO,
        "scenes": [],
    }
    wavs = []
    gaps = []  # gap after scene i (speaker change = longer pause)
    for i in range(len(scenes) - 1):
        a, b = scenes[i], scenes[i + 1]
        changed = (scene_voice(a, i) != scene_voice(b, i + 1)
                   or scene_role(a) != scene_role(b))
        gaps.append(GAP_SPEAKER_CHANGE if changed else GAP)
    cursor = LEAD
    for i, scene in enumerate(scenes):
        mp3, words = await synth(scene, i, data_dir, script)
        dur = probe_duration(mp3)
        wav = os.path.join(data_dir, f"scene{i}.wav")
        subprocess.check_call(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", mp3,
             "-ar", "48000", "-ac", "1", wav])
        wavs.append(wav)
        timings["scenes"].append({
            "index": i,
            "start": round(cursor, 3),
            "end": round(cursor + dur, 3),
            "display": scene["display"],
            "termAr": scene.get("termAr", ""),
            "termEn": scene.get("termEn", ""),
            "voice": scene_voice(scene, i),
            "rate": scene_rate(scene, script, i),
            "pitch": scene_pitch(scene, i),
            "role": scene_role(scene),
            "speaker": scene.get("speaker", ""),
            "emotion": scene.get("emotion", "neutral"),
            "visual": scene.get("visual", {}),
            "words": [{"text": w["text"],
                       "start": round(cursor + w["start"], 3),
                       "end": round(cursor + w["end"], 3)} for w in words],
            "displayWords": scene["display"].replace("؟", " ؟").replace(".", " .").split(),
        })
        cursor += dur + (gaps[i] if i < len(gaps) else GAP)
        print(f"scene {i}: {dur:.2f}s, {len(words)} word boundaries, "
              f"{scene_voice(scene, i)} {scene_rate(scene, script, i)}")

    total = cursor - GAP + OUTRO  # cursor overshoots by one GAP after last scene
    timings["duration"] = round(total, 3)

    # mix.wav: lead + scenes with 0.45/0.65 s gaps + outro, loudnorm -16 LUFS.
    inputs, labels = [], []
    inputs += ["-f", "lavfi", "-t", str(LEAD), "-i", "anullsrc=r=48000:cl=mono"]
    labels.append("[0:a]")
    n = 1
    for i, wav in enumerate(wavs):
        inputs += ["-i", wav]
        labels.append(f"[{n}:a]")
        n += 1
        if i < len(wavs) - 1:
            inputs += ["-f", "lavfi", "-t", str(gaps[i]), "-i", "anullsrc=r=48000:cl=mono"]
            labels.append(f"[{n}:a]")
            n += 1
    inputs += ["-f", "lavfi", "-t", str(OUTRO), "-i", "anullsrc=r=48000:cl=mono"]
    labels.append(f"[{n}:a]")
    filt = "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,loudnorm=I=-16:TP=-3:LRA=11[out]"
    subprocess.check_call(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs,
         "-filter_complex", filt, "-map", "[out]",
         os.path.join(data_dir, "mix.wav")])

    with open(os.path.join(data_dir, "timings.json"), "w", encoding="utf-8") as f:
        json.dump(timings, f, ensure_ascii=False, indent=1)
    print(f"total duration {total:.2f}s -> {os.path.join(data_dir, 'mix.wav')}")


if __name__ == "__main__":
    asyncio.run(main())
