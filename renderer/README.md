# Med Pro renderer — 8 styles

Parameterized vertical renderer (1080×1920) for Med Pro medical shorts.
**Rendering runs on GitHub Actions only — never locally.**
One script JSON + a style name in; frames + normalized voice mix out.
Identity in every style: maroon `#6E1423` / gold `#C9A227` / ivory `#F7F1E5`,
RTL word-highlight captions locked to WordBoundary timings, Arabic+English
term card, progress bar, Med Pro end card.

## Files

| file | job |
|---|---|
| `index.html` + `renderer.js` | canvas drawing, all 8 styles (`window.setData`, `window.draw(t)`) |
| `render.mjs` | Puppeteer frame capture: `--script`, `--style`, `--timings`, `--frames`, `--fps` |
| `tts.py` | free edge-tts **diversified cast** (Hamed/Salma/Shakir/Zariyah/Hamdan/Fatima/Layla by role, pitch/rate shaped), one utterance per scene, 0.45 s gaps (0.65 s speaker change), loudnorm −16 LUFS → `data/mix.wav` + `data/timings.json` |
| `verify_voice.py` | faster-whisper ASR gate; flags medical-term mismatches (exit 2), `--soft` = report only |
| `examples/<style>.json` | one runnable example script per style (same ACL topic) |
| `package.json` | puppeteer dependency |

## The 8 styles

| style | look | fps |
|---|---|---|
| `inside-out` | flat hero + x-ray panel, organ cutaway, scan line | 30 |
| `deep-dive` | vessel tunnel, rushing rings + blood cells, glowing organ zoom | 24 |
| `stick-story` | black stick people, big white eyes, room, gold step card | 30 |
| `tall-tale` | sunny toy town + clinic, bouncing toon hero, دكتور ميدبرو | 30 |
| `night-file` | dark case-file, one lamp, red-rim silhouette, evidence photo, stamp, grain | 24 |
| `paper-atlas` | cut-paper map on parchment, crimson route, compass, gold ribbon, wax seal | 30 |
| `presenter` | دكتور ميدبرو left third pointing at a drawing board (sketch / kinetic claim / checklist) | 30 |
| `drama` | cartoon close-up faces, tear beat, name tags, big Arabic captions | 30 |

## Script JSON schema

```json
{
  "id": "g634",
  "style": "inside-out",
  "series": "أفكار طبية غريبة",
  "title": "ليش الركبة بتخونك بعد إصابة الرباط المتصالب الأمامي؟",
  "reference": "Drive reference / guideline this is grounded in (required before production)",
  "rate": "+35%",
  "scenes": [
    {
      "display": "ليش الركبة ممكن تخونك بعد إصابة الرباط المتصالب الأمامي؟",
      "tts": "ليش الركبة ممكن تخونك بعد إصابة الرِّباطِ المُتَصَالِبِ الأَمَامِيّ؟",
      "voice": "ar-SA-HamedNeural",
      "rate": "+35%",
      "speaker": "doctor",
      "emotion": "shock",
      "termAr": "الرباط المتصالب الأمامي",
      "termEn": "Anterior Cruciate Ligament (ACL)",
      "terms": ["الرباط المتصالب الأمامي"],
      "visual": { "organ": "knee", "state": "normal" }
    }
  ]
}
```

Rules that are enforced or assumed:

- **Voices are only** `ar-EG-SalmaNeural` (female) and `ar-SA-HamedNeural`
  (male/host/دكتور ميدبرو) — the free old-Drive recipe, safe at
  thousand-video scale. `tts.py` rejects anything else.
  `speaker` defaults: `doctor`/`narrator`/`patient-male` → Hamed,
  `patient`/`patient-female`/`second` → Salma.
- **Rates:** stories `+45%`, competitions `+25%`, default `+35%`
  (per scene or top-level `rate`). 0.30 s gap, 0.45 s lead, 0.9 s outro.
- **`tts` text carries full diacritics on medical terms** and phonetic Arabic
  for foreign names (لَاخْمَان); `display` stays plain. Captions use `display`.
- **`emotion`:** `neutral|happy|worried|scared|sad|shock|pain|determined|sleepy`
  — drives brows/eyes/mouth in every character style.
- **`terms[]`** (plus `termAr`) are what the ASR gate must hear; a mismatch
  fails the gate and that scene gets regenerated.

### `visual` vocabulary (all optional, per style)

- Common: `organ` = `knee|heart|lungs|stomach|brain|body`,
  `state` (knee) = `normal|torn|swell|shift`, `kind` = `danger|checklist|mri|…`,
  `label` (pill with leader line), `items[]` (checklist rows).
- `stick-story`: `kind` = `walk|think|two|night`, `thought` (bubble text), `night: true`.
- `night-file`: `fileLabel`, `stamp` (red stamp text), `dateStamp` (typewriter line).
- `paper-atlas`: `ribbon` (gold ribbon text).
- `presenter`: `kind` = `claim` (+ `claim` text) | `checklist` | organ sketch.
- `drama`: `location` = `clinic|home`, `locationLabel`, `patientName`
  (semi-realistic: أبو أحمد، أم سامر، الشاب كريم), `patient` = `female|male`,
  `tear: true` for the tear beat.

## GitHub Actions usage

Add a workflow like this (one job per video; matrix over styles/scripts to
batch). Nothing renders locally; frames are encoded on the runner.

```yaml
name: Render Med Pro video
on:
  workflow_dispatch:
    inputs:
      script: { description: 'script path in repo', required: true }
      style:  { description: 'style override (blank = script style)', required: false }
jobs:
  render:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: '20' }
      - uses: actions/setup-python@v5
        with: { python-version: '3.12' }
      - name: System tools + Arabic fonts
        run: |
          sudo apt-get update -qq
          sudo apt-get install -y -qq ffmpeg fonts-noto-core fonts-noto-ui-core
      - name: Voice tools
        run: pip install -q edge-tts faster-whisper
      - name: Generate voice (Salma/Hamed, word timings)
        run: python3 renderer/tts.py "${{ inputs.script }}"
      - name: ASR voice gate (medical terms must be heard)
        run: python3 renderer/verify_voice.py "${{ inputs.script }}"
      - name: Render frames
        working-directory: renderer
        run: |
          npm install --no-fund --no-audit
          node render.mjs --script "../${{ inputs.script }}" \
            ${{ inputs.style && format('--style {0}', inputs.style) || '' }}
      - name: Encode MP4 1080x1920
        run: |
          DIR=$(dirname "${{ inputs.script }}")
          FPS=30; case "${{ inputs.style }}" in deep-dive|night-file) FPS=24;; esac
          mkdir -p "$DIR/renders"
          ffmpeg -y -loglevel error -framerate $FPS -i "$DIR/frames/f%05d.png" \
            -i "$DIR/data/mix.wav" -c:v libx264 -pix_fmt yuv420p -r $FPS \
            -crf 18 -preset medium -c:a aac -b:a 192k -shortest \
            -movflags +faststart "$DIR/renders/video.mp4"
          ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate \
            -show_entries format=duration,size -of default=noprint_wrappers=1 \
            "$DIR/renders/video.mp4" | tee "$DIR/renders/ffprobe.txt"
          ffmpeg -y -loglevel error -i "$DIR/renders/video.mp4" \
            -vf "fps=1/4,scale=270:480,tile=4x3" -frames:v 1 "$DIR/renders/contact-sheet.jpg"
      - uses: actions/upload-artifact@v4
        with:
          name: medpro-video
          path: |
            **/renders/video.mp4
            **/renders/contact-sheet.jpg
            **/renders/ffprobe.txt
            **/data/timings.json
            **/data/voice-report.json
          retention-days: 14
```

Notes:

- `tts.py` / `verify_voice.py` write `data/` **next to the script**;
  `render.mjs` reads `<scriptdir>/data/timings.json` and writes
  `<scriptdir>/frames/` (override with `--timings` / `--frames`).
- The ASR gate exits `2` on a medical-term mismatch so the job fails loudly;
  add `--soft` (or `continue-on-error: true`) only for drafts.
- Verify every rendered video by eye (contact sheet) and ear before saving
  to Drive; no public publishing without the doctor's word.
- Syntax checks (safe anywhere, no rendering):
  `node --check renderer/renderer.js && node --check renderer/render.mjs &&
   python3 -m py_compile renderer/tts.py renderer/verify_voice.py`
