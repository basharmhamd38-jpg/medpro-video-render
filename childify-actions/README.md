# Childify — تحويل الشخصيات لأطفال

يحول أي مشهد فيديو: نفس الشخصية ونفس الملامح ونفس اللباس ونفس المكان،
لكن كطفل. الملابس والخلفية والصوت الأصلي بدون تغيير.
إذا ما في وجه بالإطار، بيمر كما هو.

## وضعان

| الوضع | المحرك | السرعة | الجودة |
|---|---|---|---|
| `warp` | OpenCV warp محلي على الوجه | سريع | معتدلة، ملامح محفوظة |
| `sam` | SAM (StyleGAN age transformation) لعمر مستهدف | بطيء على CPU | وجه أصغر بنفس الهوية |
| `cradle` | Cradle2Cane (NeurIPS 2025، SDXL-Turbo مرحلتين) | بطيء جداً على CPU (دقائق/وجه) | الأقوى: تحويل عمر حقيقي بهوية محفوظة |

### وضع SAM

- المحرك: [yuval-alaluf/SAM](https://github.com/yuval-alaluf/SAM) (MIT) —
  "Only a Matter of Style: Age Transformation Using a Style-Based Regression
  Model" (SIGGRAPH 2021). تحويل عمر 0–100 مع الحفاظ على الهوية.
- الـ checkpoint `sam_ffhq_aging.pt` (~2.27GB) بينزّل داخل الـ runner من
  مرآة Hugging Face `aimi-models/sam-aging` وبيتخزن بـ Actions cache.
- محاذاة الوجه FFHQ بـ dlib 68 landmarks، ثم SAM لعمر طفل محسوب لكل
  شخصية، ثم دمج الوجه المحوّل بالإطار الأصلي بقناع feathered
  حتى تبقى الملابس والخلفية وحواف الشعر أصلية.
- **أعمار مختلفة حسب الشخصية** (`age_min`/`age_max`، افتراضي 5–13):
  عمر الوجه الظاهر بينقدّر بنموذج OpenCV age-net (بينزّل داخل الـ runner)
  وبيتحوّل خطياً: ظاهر ~20 ← `age_min` (طفل 5–6)، ظاهر ~70 ← `age_max`
  (12–13)، مع clamp عند الطرفين — ففروق العمر بين الشخصيات بتضل محفوظة.
  التقدير بياخد median أول 3 عينات لكل شخصية وبيثبت بعدها. إذا فشل
  التقدير بيستخدم وسط المجال. `age_min == age_max` بيلغي المجال وبيثبّت
  كل الوجوه على `target_age`.
- `keyframe_every` (افتراضي 5): SAM بيشتغل كل N إطار فقط، وبينها الوجه
  المحوّل المخزّن بينعاد تشكيله على حركة الراس — هيك CPU بيصير عملي.
- **كشف الوجوه:** MediaPipe FaceDetection بنموذجيه (قصير + كامل المدى،
  ثقة منخفضة 0.30) على إطار مكبّر، مع dlib HOG بـ upsampling وHaar
  كاحتياط أخير — Haar وحده كان يفوّت الوجوه الصغيرة والجانبية بمشاهد
  الحلقة. كل shard بيطبع سطر `CHILDIFY_SUMMARY` فيه الوجوه المكتشفة
  مقابل المحوّلة فعلياً، وبوضع SAM إذا التحويل صفر الـ shard **بيفشل**
  وما بيمرّر الوجوه الأصلية بصمت.
- **حدود صريحة:** CPU بطيء جداً مقارنة بـ GPU. ابدأ بمدة قصيرة
  (مثلاً `duration=30`) وshards كتيرة، وبعد ما تتأكد من الجودة كبّر.
  أول تشغيل أبطأ بسبب تنزيل الـ checkpoint؛ اللي بعده من الـ cache.

## التشغيل (GitHub Actions فقط — ممنوع الرندر المحلي)

1. ارفع الملفات للمستودع العام `basharmhamd38-jpg/medpro-video-render` بهذا الترتيب:
   - `childify-actions/childify_shard.py`
   - `childify-actions/README.md`
   - `.github/workflows/render-childify.yml` ← أخيراً
2. من تبويب Actions اختر **Render childify (characters to children)** ثم Run workflow:
   - `video_url`: رابط الفيديو (يوتيوب أو رابط مباشر)
   - `mode`: `warp` سريع، `sam`، أو `cradle` الأقوى (أول اختبار: `only_shard=0` + `max_engine_runs=2` + `keyframe_every=10`)
   - `age_min` / `age_max`: مجال أعمار الأطفال حسب عمر الشخصية
     (افتراضي 5–13: الشاب 5–6، الكبير 12–13)
   - `target_age`: عمر ثابت لكل الوجوه، فقط إذا `age_min == age_max`
     (افتراضي 8)
   - `keyframe_every`: كل كم إطار يشتغل SAM (افتراضي 5)
   - `start` / `duration`: البداية والمدة بالثواني (0 = لآخر الفيديو)
   - `shards`: عدد الأجزاء المتوازية 1–20 (افتراضي 10)
   - `only_shard`: إعادة تشغيل shard واحد فقط برقمه (فارغ = الكل)
   - `fps`: إطارات بالثانية (افتراضي 10)
   - `cartoonize`: تحويل كرتوني إضافي بعد الأطفال (افتراضي مطفي)
3. كل جزء بينزل كـ artifact باسم `childify-shard-N` وفيه الصوت الأصلي لجزئه.
   التجميع النهائي: concat للأجزاء بالترتيب (تجميع فقط، مو رندر).
