#!/usr/bin/env python3
"""Mass script generator: idea-bank-1000.csv rows -> script JSONs.

Deterministic by row id. Usage:
  python3 production/generate_scripts.py --start 0 --count 200 --out production/mass
Each script: 12 scenes, hook/mechanism/signs/myth/red-flags/advice/close,
phrasing templates rotated by id so videos are not identical, diversified
voices by role, diacritized medical terms in tts only, term cards AR+EN,
visual description matching narration. No doses/numbers invented.
"""
import argparse, csv, hashlib, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STYLE_KEY = {"Inside Out": "inside-out", "Deep Dive 3D": "deep-dive",
             "Stick Story": "stick-story", "Tall Tale 3D": "tall-tale",
             "Night File 3D": "night-file", "Paper Atlas": "paper-atlas",
             "Presenter": "presenter", "Drama": "drama"}
STYLE_AR = {"inside-out": "Inside Out — من الداخل", "deep-dive": "Deep Dive 3D — غوص بالجسم",
            "stick-story": "Stick Story — قصة عصي", "tall-tale": "Tall Tale 3D — حكاية مرحة",
            "night-file": "Night File 3D — ملف الليل", "paper-atlas": "Paper Atlas — أطلس ورقي",
            "presenter": "Presenter — مقدم", "drama": "Drama — دراما العيادة"}
SPEC_AR = {"Cardiology": "طب القلب", "Neurology": "طب الأعصاب", "Pulmonology": "طب الرئة",
           "Gastroenterology": "طب الجهاز الهضمي", "Endocrinology": "طب الغدد والسكري",
           "Renal": "طب الكلى", "Infectious & Microbiology": "الأمراض المعدية",
           "Hematology": "طب الدم", "Rheumatology & Orthopedics": "الروماتيزم والعظام",
           "Psychiatry": "الطب النفسي", "Dermatology": "طب الجلد",
           "ENT & Ophthalmology": "الأنف والأذن والعيون"}

# term -> diacritized (tts only)
DIAC = {
 "القلب": "القَلْب", "الأكسجين": "الأُكْسِجِين", "الدم": "الدَّم", "الضغط": "الضَّغْط",
 "الشريان": "الشِّرْيَان", "الشرايين": "الشَّرَايِين", "الوريد": "الوَرِيد", "الجلطة": "الجَلْطَة",
 "الخثرة": "الخَثْرَة", "النبض": "النَّبْض", "الرئتان": "الرِّئَتَان", "الرئة": "الرِّئَة",
 "التنفس": "التَّنَفُّس", "القصبات": "القَصَبَات", "المعدة": "المَعِدَة", "الحمض": "الحَمْض",
 "الكبد": "الكَبِد", "الأمعاء": "الأَمْعَاء", "القولون": "القُولُون", "البنكرياس": "البَنْكِرْيَاس",
 "الأنسولين": "الأَنْسُولِين", "السكر": "السُّكَّر", "الغدة": "الغُدَّة", "الهرمون": "الهُرْمُون",
 "الكلى": "الكِلَى", "الكلية": "الكِلْيَة", "البول": "البَوْل", "المثانة": "المَثَانَة",
 "البروتين": "البْرُوتِين", "الالتهاب": "الالْتِهَاب", "البكتيريا": "البَكْتِيرْيَا",
 "الفيروس": "الفَيْرُوس", "المناعة": "المَنَاعَة", "الحرارة": "الحَرَارَة", "المضاد": "المُضَاد",
 "فقر الدم": "فَقْر الدَّم", "الهيموغلوبين": "الهِيمُوغْلُوبِين", "الحديد": "الحَدِيد",
 "الصفائح": "الصَّفَائِح", "النزيف": "النَّزِيف", "المفصل": "المَفْصِل", "المفاصل": "المَفَاصِل",
 "العظم": "العَظْم", "العظام": "العِظَام", "العضلات": "العَضَلَات", "الغضروف": "الغُضْرُوف",
 "الدماغ": "الدِّمَاغ", "الأعصاب": "الأَعْصَاب", "العصب": "العَصَب", "الصداع": "الصُّدَاع",
 "الدوخة": "الدَّوْخَة", "النوم": "النَّوْم", "القلق": "القَلَق", "الاكتئاب": "الاكْتِئَاب",
 "الجلد": "الجِلْد", "الحكة": "الحِكَّة", "الطفح": "الطَّفْح", "الحساسية": "الحَسَاسِيَّة",
 "العين": "العَيْن", "الأذن": "الأُذُن", "الأنف": "الأَنْف", "الحلق": "الحَلْق",
 "الجيوب": "الجُيُوب", "السمع": "السَّمْع", "البصر": "البَصَر", "الكوليسترول": "الكُولِيسْتِرُول",
 "الدهون": "الدُّهُون", "الوزن": "الوَزْن", "الألم": "الأَلَم", "التعب": "التَّعَب",
 "الغثيان": "الغَثَيَان", "القيء": "القَيْء", "الإسهال": "الإِسْهَال", "الإمساك": "الإِمْسَاك",
 "اليرقان": "اليَرَقَان", "التورم": "التَّوَرُّم", "السعال": "السُّعَال", "البلغم": "البَلْغَم",
 "الربو": "الرَّبْو", "الدرقية": "الدَّرَقِيَّة", "الكورتيزول": "الكُورْتِيزُول",
 "الذبحة": "الذَّبْحَة", "الصمام": "الصِّمَام", "الرجفان": "الرَّجَفَان", "الأذيني": "الأُذَيْنِي",
 "الاحتشاء": "الاحْتِشَاء", "التاجي": "التَّاجِي", "السكري": "السُّكَّرِي", "النقرس": "النِّقْرِس",
 "اليوريك": "اليُورِيك", "الهربس": "الهِرْبِس", "الأكزيما": "الأَكْزِيمَا", "الصدفية": "الصَّدَفِيَّة",
 "الشقيقة": "الشَّقِيقَة", "الصرع": "الصَّرَع", "الجلطة الدماغية": "الجَلْطَة الدِّمَاغِيَّة",
 "الزهايمر": "الزَّهَايْمَر", "باركنسون": "بَارْكِنْسُون", "التهاب الكبد": "الْتِهَاب الكَبِد",
 "القرحة": "القُرْحَة", "الارتجاع": "الارْتِجَاع", "المرارة": "المَرَارَة", "الحصى": "الحَصَى",
 "البروستات": "البْرُوسْتَات", "الأنيميا": "الأَنِيمْيَا", "التخثر": "التَّخَثُّر",
}
DIAC_RE = re.compile("|".join(re.escape(k) for k in sorted(DIAC, key=len, reverse=True)))

def diacritize(text):
    return DIAC_RE.sub(lambda m: DIAC[m.group(0)], text)

def undiacritize(text):
    return re.sub(r"[\u064b-\u0652\u0640]", "", text)

def pick(options, seed, salt):
    h = int(hashlib.md5(f"{seed}:{salt}".encode()).hexdigest(), 16)
    return options[h % len(options)]

HOOKS = ["{title} هاي مو خرافة، هاي آلية حقيقية بجسمك.",
         "سؤال بيخوف ناس كتير: {title} الجواب أبسط مما بتتخيل.",
         "{title} إذا فهمت السبب، بتعرف إمتى تطمن وإمتى تراجع.",
         "وقف شوي. {title} خلينا نفككها خطوة خطوة."]
MECH = ["اللي بيصير فعليا: {mech}.",
        "من جوا الجسم، القصة هيك: {mech}.",
        "الآلية باختصار: {mech}، ولهيك بيظهر العرض.",
        "تخيل المشهد داخل الجسم: {mech}."]
SIGNS = ["العلامات اللي بتلفت النظر: {signs}.",
         "عادة بيرافقها {signs}، وبتختلف من شخص لشخص.",
         "انتبه لهالإشارات: {signs}."]
MYTHS = ["الغلط الشائع إنو الموضوع بينترك لحاله دايمًا. الصح إنو التقييم بيفرق.",
         "مو كل عرض معناه خطر، ومو كل سكوت معناه أمان. السياق هو الحكم.",
         "ناس بتجرب وصفات عشوائية وبتضيع وقت. التشخيص الصح أول خطوة."]
RED = ["علامة الخطر اللي ما بتنتظر: {red}. هون المراجعة العاجلة واجبة.",
       "إذا صار {red}، لا تنتظر ولا تجرب بالبيت، اطلب تقييم عاجل.",
       "الخط الأحمر هو {red}. عندها الوقت بيفرق كتير."]
ADVICE = ["الخطوة العملية: احكي الأعراض بدقة، واذكر أدويتك وتاريخك الصحي كامل.",
          "سجل إمتى بيبدأ العرض وشو بيزيده وشو بيخففه، هالمعلومة بتساعد الطبيب كتير.",
          "لا توقف دوا ولا تبدأ دوا من حالك، القرار بعد فحص وتقييم."]
CLOSE = ["الخلاصة: افهم الآلية، راقب العلامات، ولا تتجاهل الخط الأحمر.",
         "هيك صارت الصورة واضحة: سبب مفهوم، وعلامات معروفة، وتصرف صح.",
         "تذكر: جسمك بيحكي، ومهمتك تسمعه صح وتتصرف بوقتك."]

# role sets per style: (speaker, role) rotation
CASTS = {
 "drama": [("أبو أحمد", "patient-m"), ("دكتور ميدبرو", "doctor"),
           ("أم سامر", "patient-f"), ("دكتور ميدبرو", "doctor")],
 "stick-story": [("زقزوق", "playful"), ("دكتور ميدبرو", "doctor")],
 "tall-tale": [("زقزوق", "playful"), ("الراوية", "narrator-f"), ("دكتور ميدبرو", "doctor")],
 "presenter": [("دكتور ميدبرو", "doctor"), ("سائل", "second-f")],
 "night-file": [("المحقق", "narrator-m"), ("المحقق", "narrator-m"), ("دكتور ميدبرو", "doctor")],
 "paper-atlas": [("الراوية", "narrator-f"), ("الراوية", "narrator-f"), ("دكتور ميدبرو", "doctor")],
 "inside-out": [("الراوي", "narrator-m"), ("الراوي", "narrator-m"), ("دكتور ميدبرو", "doctor")],
 "deep-dive": [("الراوية", "narrator-f"), ("زقزوق", "playful"), ("دكتور ميدبرو", "doctor")],
}
# rotate narrator gender by id for variety in narrator-led styles
ALT_CAST = {"inside-out": [("الراوية", "narrator-f"), ("دكتور ميدبرو", "doctor")],
            "deep-dive": [("الراوي", "narrator-m"), ("زقزوق", "playful"), ("دكتور ميدبرو", "doctor")],
            "night-file": [("المحققة", "second-f"), ("دكتور ميدبرو", "doctor")],
            "paper-atlas": [("الراوي", "narrator-m"), ("دكتور ميدبرو", "doctor")]}

def build_script(row):
    rid = int(row["id"]); style = STYLE_KEY[row["style"]]
    title = undiacritize(row["title_ar"]).strip()
    mech = undiacritize(row.get("mechanism") or row["fact"]).strip().rstrip(".")
    signs = undiacritize(row.get("signs") or "أعراض بتتكرر وبتزيد مع الوقت").strip().rstrip(".")
    red = undiacritize(row.get("redflag") or "تدهور سريع أو عرض شديد مفاجئ").strip().rstrip(".")
    term_ar = (row.get("term_ar") or title.split(":")[0]).strip()
    term_en = (row.get("term_en") or "Medical Term").strip()
    cast = CASTS[style]
    if style in ALT_CAST and rid % 2:
        cast = ALT_CAST[style]
    lines = [
        pick(HOOKS, rid, "h").format(title=title),
        f"ليش بيصير هيك؟ لأن {mech}.",
        pick(MECH, rid, "m").format(mech=mech),
        f"وهاد بيشرح ليش العرض بيظهر بهالشكل بالذات، مو صدفة.",
        pick(SIGNS, rid, "s").format(signs=signs),
        f"إذا لاحظت {signs}، لا تستهين فيها وسجل توقيتها.",
        pick(MYTHS, rid, "y"),
        pick(RED, rid, "r").format(red=red),
        pick(ADVICE, rid, "a"),
        f"الطبيب بيربط الأعراض بالفحص والتحاليل المناسبة قبل ما يقرر.",
        pick(CLOSE, rid, "c"),
        "شارك الفيديو مع حدا ممكن يستفيد، وخلي المعلومة الصح توصل.",
    ]
    terms = [(term_ar, term_en), ("الآلية", "Mechanism"), (term_ar, term_en),
             ("السبب", "Cause"), ("العلامات", "Signs"), ("المتابعة", "Follow-up"),
             ("خرافة شائعة", "Common Myth"), ("علامة خطر", "Red Flag"),
             ("التقييم", "Evaluation"), ("التشخيص", "Diagnosis"),
             ("الخلاصة", "Summary"), (term_ar, term_en)]
    visuals = [f"مشهد افتتاحي يجسد: {title}",
               f"رسم متحرك للآلية: {mech}",
               f"تقريب داخل الجسم يوضح {term_ar}",
               "مقارنة قبل وبعد داخل العضو المصاب",
               f"شخصية تظهر عليها العلامات: {signs}",
               "تقويم وملاحظات تتبع الأعراض",
               "علامة استفهام كبيرة تنكسر فوق خرافة",
               f"إشارة تحذير حمراء: {red}",
               "عيادة: حوار هادئ وتدوين ملاحظات",
               "فحوصات وتحاليل على طاولة الطبيب",
               "ملخص بصري بثلاث نقاط",
               "شخصية تلوح ومشاركة المعلومة"]
    scenes = []
    for i, (line, (tar, ten), vis) in enumerate(zip(lines, terms, visuals)):
        speaker, role = cast[i % len(cast)]
        if i == 7:  # red-flag always doctor voice
            speaker, role = "دكتور ميدبرو", "doctor"
        scenes.append({"n": i + 1, "speaker": speaker, "role": role,
                       "display": undiacritize(line), "tts": diacritize(undiacritize(line)),
                       "gapAfterSeconds": 0.45, "termAr": tar, "termEn": ten,
                       "visual": vis, "emotion": "واضح"})
    return {"id": f"mass-{rid:04d}", "style": style, "styleAr": STYLE_AR[style],
            "title": title, "specialty": SPEC_AR.get(row["specialty"], row["specialty"]),
            "ideaType": row["idea_type"],
            "reference": f"Drive reference: {row['reference']} — حقائق كتابية قياسية بصياغة أصلية",
            "voice": "diversified free edge-tts cast by role",
            "gapSeconds": 0.45, "targetDurationSeconds": "50-75",
            "spokenWordsApprox": sum(len(s["display"].split()) for s in scenes),
            "status": "mass-production-ready-not-for-publishing", "scenes": scenes}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--bank", default=os.path.join(ROOT, "idea-bank-1000.csv"))
    ap.add_argument("--out", default=os.path.join(ROOT, "production", "mass"))
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.bank, encoding="utf-8")))
    sel = rows[a.start:a.start + a.count]
    os.makedirs(a.out, exist_ok=True)
    manifest = []
    for row in sel:
        s = build_script(row)
        name = f"{s['id']}-{s['style']}.json"
        json.dump(s, open(os.path.join(a.out, name), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        manifest.append({"file": name, "id": s["id"], "style": s["style"],
                         "title": s["title"], "specialty": row["specialty"],
                         "idea_type": row["idea_type"]})
    json.dump(manifest, open(os.path.join(a.out, "manifest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"generated {len(manifest)} scripts -> {a.out}")

if __name__ == "__main__":
    main()
