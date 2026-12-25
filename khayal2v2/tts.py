#!/usr/bin/env python3
"""Voiceover segments for khayal2 v2.
Owner rejected the v1 voice (Hamed +18%). This uses a Syrian male voice at
natural speed. Segments are separate files (audio/segN.mp3) aligned to scene
starts in mix.py, so any segment can be swapped later (e.g. with the Muse
voice sample the owner is judging) without touching the render.
"""
import asyncio, os
import edge_tts

BASE = os.path.dirname(os.path.abspath(__file__))
VOICE = os.environ.get("KHAYAL_VOICE", "ar-SY-LaithNeural")
RATE = os.environ.get("KHAYAL_RATE", "+0%")
TEXTS = [
    "عاجل! مئة ألف جندي إسرائيلي، والجيش الإسرائيلي يعلن الحرب على سوريا!",
    "القوات بدأت تتحرك! الدبابات تعبر الحدود نحو الجنوب السوري.",
    "على الخريطة: الهدف الأول هو القنيطرة. القوات تتقدم خطوة خطوة، ودمشق هي الهدف البعيد.",
    "وبعد معركة على أبوابها... سقطت القنيطرة، ورُفع العلم فوقها!",
    "لكن جيش حماية سوريا يتجمع! كل تعليق جندي مدافع، لايك جندي، متابعة عشرة جنود، مشاركة دبابة، حفظ عربتين مدرعتين!",
    "اكتب اسم محافظتك أو دولتك اللي رح تفزع لنصرة سوريا والإسلام! ومنشن ثلاثة من أصحابك، بتنضم سرية كاملة.",
    "كيف تدخل المحاكاة؟ علّق، تابع، منشن أصحابك، وشارك واحفظ الفيديو!",
    "القنيطرة سقطت... مين التالي؟ درعا أم السويداء؟ اكتب توقعك واسم محافظتك بالتعليقات، وبالجزء الجاي بنعلن الأعداد الحقيقية واسم القائد!",
]

async def main():
    # Approved Muse-voice segments ship in audio/; only synthesize missing
    # ones (fallback voice) so the render never depends on a rejected voice.
    os.makedirs(os.path.join(BASE, "audio"), exist_ok=True)
    for i, text in enumerate(TEXTS, 1):
        out = os.path.join(BASE, "audio", f"seg{i}.mp3")
        if os.path.exists(out) and os.path.getsize(out) > 5000:
            print("keep approved segment", out)
            continue
        comm = edge_tts.Communicate(text, VOICE, rate=RATE, pitch="-2Hz")
        await comm.save(out)
        print(out, os.path.getsize(out))

if __name__ == "__main__":
    asyncio.run(main())
