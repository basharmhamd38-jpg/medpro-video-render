#!/usr/bin/env python3
import asyncio, os
import edge_tts

BASE = os.path.dirname(os.path.abspath(__file__))
TEXTS = [
    "انتهت المهلة... الجيش جاهز، لكن القائد ما ظهر بعد.",
    "وفجأة... خبر عاجل! الجيش الإسرائيلي يعلن الحرب على سوريا، والقوات بدأت تتحرك!",
    "اليوم الأول: عبور الحدود، والسيطرة على القنيطرة.",
    "اليوم الثالث: التقدم في درعا.",
    "اليوم الخامس: السويداء محاصرة.",
    "اليوم السابع: القوات على أبواب دمشق!",
    "دمشق ما بتنحمى لحالها... اكتب بالتعليقات اسم محافظتك أو دولتك اللي رح تفزع لنصرة سوريا والإسلام، وكل تعليق جندي بينضم لجيش حماية سوريا!",
    "كل محافظة كتيبة باسمها... ومنشن ثلاثة من أصحابك، بتنضم سرية كاملة للجيش!",
    "وين يكون خط الدفاع الأول عن دمشق؟ الكسوة، داريا، أم قطنا؟ اكتب اختيارك بالتعليقات، والأكثر تصويتاً هو خط الدفاع بالجزء الثالث!",
]

async def main():
    os.makedirs(os.path.join(BASE, "audio"), exist_ok=True)
    for i, text in enumerate(TEXTS, 1):
        out = os.path.join(BASE, "audio", f"seg{i}.mp3")
        comm = edge_tts.Communicate(text, "ar-SA-HamedNeural", rate="+18%")
        await comm.save(out)
        print(out, os.path.getsize(out))

if __name__ == "__main__":
    asyncio.run(main())
