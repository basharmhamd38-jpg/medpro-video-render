#!/usr/bin/env python3
"""Generate Arabic voiceover per scene (one utterance per scene) with word timings."""
import asyncio, json, os, subprocess, sys
import edge_tts

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)
script = json.load(open(os.path.join(ROOT, "script.json"), encoding="utf-8"))
VOICE = script["voice"]
GAP = 0.25

def probe_duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", path], text=True)
    return float(json.loads(out)["format"]["duration"])

async def synth(scene, idx):
    mp3 = os.path.join(DATA, f"scene{idx}.mp3")
    comm = edge_tts.Communicate(scene["tts"], VOICE,
                                 rate=scene.get("rate", "-5%"),
                                 pitch=scene.get("pitch", "0Hz"),
                                 boundary="WordBoundary")
    words = []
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
        raise RuntimeError(f"scene {idx}: no WordBoundary events")
    return mp3, words

async def main():
    timings = {"voice": VOICE, "scenes": []}
    wavs = []
    cursor = 0.45  # lead silence
    for i, scene in enumerate(script["scenes"]):
        mp3, words = await synth(scene, i)
        dur = probe_duration(mp3)
        wav = os.path.join(DATA, f"scene{i}.wav")
        subprocess.check_call(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3,
                               "-ar", "48000", "-ac", "1", wav])
        wavs.append(wav)
        display_words = scene["display"].replace("؟", " ؟").replace(".", " .").split()
        timings["scenes"].append({
            "index": i, "start": cursor, "end": cursor + dur,
            "display": scene["display"], "termAr": scene["termAr"], "termEn": scene["termEn"],
            "words": [{"text": w["text"], "start": cursor + w["start"], "end": cursor + w["end"]}
                      for w in words],
            "displayWords": display_words,
        })
        cursor += dur + GAP
        print(f"scene {i}: {dur:.2f}s, {len(words)} word boundaries")
    total = cursor - GAP + 0.9  # outro
    timings["duration"] = total
    # Build mix.wav: lead silence + scenes with gaps + outro silence, loudness-normalized.
    inputs, filters, labels = [], [], []
    inputs += ["-f", "lavfi", "-t", "0.45", "-i", "anullsrc=r=48000:cl=mono"]
    labels.append("[0:a]")
    n = 1
    for i, wav in enumerate(wavs):
        inputs += ["-i", wav]; labels.append(f"[{n}:a]"); n += 1
        if i < len(wavs) - 1:
            inputs += ["-f", "lavfi", "-t", str(GAP), "-i", "anullsrc=r=48000:cl=mono"]
            labels.append(f"[{n}:a]"); n += 1
    inputs += ["-f", "lavfi", "-t", "0.9", "-i", "anullsrc=r=48000:cl=mono"]
    labels.append(f"[{n}:a]")
    filt = "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,loudnorm=I=-16:TP=-3:LRA=11[out]"
    subprocess.check_call(["ffmpeg", "-y", "-loglevel", "error", *inputs,
                           "-filter_complex", filt, "-map", "[out]",
                           os.path.join(DATA, "mix.wav")])
    json.dump(timings, open(os.path.join(DATA, "timings.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"total duration {total:.2f}s")

if __name__ == "__main__":
    asyncio.run(main())
