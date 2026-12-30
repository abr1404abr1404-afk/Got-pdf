# خطة البنية المستقلة والتشغيل الذاتي — الفلقي PDF

> الحالة: وثيقة تخطيط تنفيذية، وليست ادعاءً بأن جميع البنود مكتملة.
> آخر مراجعة مرتبطة بهذه الخطة: PR #87، والفرع `fix/mobile-arabic-ocr-selfhosted-fallback`.
> الغرض: جعل وظائف الفلقي الأساسية مملوكة وموزعة ضمن البرنامج، دون اشتراط حسابات أو مفاتيح أو اشتراكات لدى خدمات OCR أو PDF خارجية.

## 1. المبدأ المعماري

- اتصال الإنترنت مسموح لتنزيل مكونات الفلقي وتحديثها.
- لا تعتمد الوظائف الأساسية على API مدفوع أو مزود OCR خارجي أو مفتاح API يملكه المستخدم.
- بعد اكتمال التهيئة، تعمل الوظائف المحلية التي تسمح بها موارد الجهاز دون الحاجة إلى CDN خارجي.
- عند استخدام خادم الفلقي، تتم المعالجة بمحركات مثبتة ضمن صورة الخادم التابعة للمشروع. لا يعني ذلك أن المعالجة تتم على هاتف المستخدم؛ يجب توضيح مكان المعالجة قبل رفع المستند.
- لا تُرفع ملفات المستخدم تلقائيًا. أي إرسال إلى خادم الفلقي يحتاج موافقة صريحة، وتبقى إعدادات الخصوصية الحالية كما هي.
- لا تُثبّت مكتبات Python أو ملفات تنفيذية عشوائيًا على جهاز المستخدم من صفحة الويب. تطبيق الويب يحمّل أصول WASM/JavaScript وملفات النماذج الموثوقة إلى مخزن المتصفح؛ أما اعتماديات Python فتُثبّت في بيئة الخادم/الحزمة الأصلية.

## 2. جرد الموجود — لا تعِد بناء هذه المكونات

الجرد التالي مبني على ملفات المصدر الحالية، وليس ضمانًا بأن كل محرك اختياري منشور أو مفعّل في بيئة الإنتاج.

| المكوّن الموجود | الملفات/المسؤولية الحالية | القرار |
|---|---|---|
| واجهة PDF | `index.html`، PDF.js | الإبقاء عليها تدريجيًا؛ لا تنشئ عارضًا جديدًا |
| إنشاء وتصدير PDF | pdf-lib في الواجهة | الإبقاء للوظائف التي يدعمها؛ ليس محررًا عامًا لمحتوى النص الأصلي |
| API | `main.py`، FastAPI | توسيع المسارات القائمة بدل إنشاء API موازٍ |
| OCR | `/api/ocr/image` و`/api/ocr/pdf`، `pytesseract`، `ocr_routing.py`، `ocr_engine_selection.py`، `ocr_quality.py`، `ocr_region_fusion.py` | تحسين التوجيه والجودة وإضافة اختبارات، لا إنشاء OCR pipeline ثانية |
| OCR عربي على الخادم | Tesseract وبيانات ara/eng ضمن Dockerfile وDockerfile.free | موجود في صور الخادم؛ يجب فحص الجاهزية عبر health endpoint |
| OCR اختياري | PaddleOCR في متطلبات النسخة الكاملة، ومحولات EasyOCR/Surya/Muharaf وخدمات اختيارية | لا تفترض توفرها؛ لا تجعلها شرطًا لتشغيل الأساس |
| معالجة الصور | OpenCV وPillow و`image_cleanup.py` | إعادة استخدام وظائف المعالجة والتنظيف |
| تحليل الجداول | `pdf_table_detection.py`، `pdf_table_model.py`، `pdf_table_writer.py`، `pdf_table_fonts.py` | توسيع نموذج الجدول الحالي، لا إنشاء كاشف ثانٍ |
| تحرير PDF الممسوح | `pdf_scanned_text_writer.py` و`pdf_scanned_text_regions.py` ومسارات الاستبدال الحالية | إكمال وربط المسارات الحالية واختبارها؛ لا تكرر كاتب PDF |
| فحص/تحرير الكائنات | `pdf_image_tools.py`، `pdf_engine_planner.py`، `document_model.py`، `pymupdf_adapter.py` | البناء على النموذج والمحولات الحالية |
| جلسة التحرير وسجل العمليات | `document_operations.py`، `pdf_editor_session.py`، `pdf_workflow_session.py`، `pdf_workflow_transaction.py` | ربطها تدريجيًا؛ لا تنشئ سجل تراجع منفصلًا |
| سلامة الملف | `pdf_integrity.py`، اختبارات round-trip والاختبارات البصرية | جعلها بوابة إلزامية لكل كاتب جديد |
| الخطوط العربية | Noto Arabic ضمن صور الخادم وخطوط الواجهة | توحيد الجرد والترخيص والتغطية؛ لا تضف حزمة خطوط مكررة دون سبب |

قبل أي إضافة، ابحث في هذه الوحدات والاختبارات وملفات Docker وواجهة المستخدم. إذا كانت الوظيفة موجودة، أصلح الربط أو الاختبار بدل كتابة بديل.

## 3. البنية المستهدفة

```text
Got-pdf/
├── index.html                         # الواجهة الحالية (تفكيك تدريجي لا إعادة كتابة)
├── config.js                          # إعدادات عنوان API فقط، بلا أسرار عميل
├── static/
│   ├── runtime-manifest.json          # قائمة أصول التشغيل والإصدارات والبصمات
│   ├── vendor/                        # نسخ مثبتة من PDF.js/Tesseract.js وغيرها
│   ├── wasm/                          # ملفات WASM المطلوبة محليًا
│   ├── models/
│   │   └── tesseract/                 # ara وeng ومعلومات الإصدارات والبصمات
│   └── fonts/                          # خطوط مرخصة ومثبتة محليًا
├── service-worker.js                  # تخزين أصول التطبيق الثابتة بعد التحقق
├── main.py                            # API الحالي؛ لا تنشئ خادمًا ثانيًا
├── ocr_* وpdf_* وdocument_*            # الوحدات الحالية المتخصصة
├── runtime/
│   ├── runtime_manifest.py             # تحقق الخادم من إصدارات المحركات
│   └── runtime_health.py               # تقرير الجاهزية والقدرات
├── scripts/
│   ├── build_runtime_manifest.py       # توليد manifest من ملفات الإصدار
│   └── verify_runtime_assets.py        # تحقق البصمات والملفات
├── tests/
│   ├── test_runtime_manifest.py
│   ├── test_runtime_health.py
│   └── fixtures/                       # ملفات اصطناعية/مرخصة فقط
└── docs/
    ├── ENGINE_CAPABILITY_INVENTORY.md
    ├── ALFAQI_INDEPENDENT_PDF_ENGINE_STRATEGY.md
    └── SELF_CONTAINED_RUNTIME_PLAN.md
```

هذا هيكل هدف مقترح؛ لا تنشئ مجلدًا أو تنقل ملفات لمجرد مطابقة الرسم. حافظ على البنية الفعلية للمستودع، وأنشئ فقط الملفات التي يحتاجها التنفيذ.

## 4. التثبيت الأول على جهاز المستخدم (تطبيق الويب)

1. تحميل صفحة الفلقي وملف `runtime-manifest.json` من نطاق الفلقي نفسه.
2. عرض شاشة «إعداد البرنامج لأول مرة» مع حجم التنزيل واللغات والمكونات المطلوبة.
3. تنزيل ملفات JavaScript/WASM وبيانات ara/eng والخطوط من مسارات مستضافة داخل المشروع نفسه، لا من CDN تابع لمكتبة خارجية.
4. التحقق من SHA-256 لكل أصل قبل استخدامه.
5. تخزين الملفات الثابتة في Cache Storage/IndexedDB بإصدار cache مرتبط بإصدار manifest.
6. عرض تقدم حقيقي لكل ملف، مع إعادة المحاولة والتنزيل الجزئي عند الانقطاع.
7. تشغيل فحص قصير لمحرك OCR (صورة اختبار اصطناعية مضمنة في التطبيق) والتحقق من وجود اللغتين.
8. حفظ حالة التهيئة بعد نجاح كل الفحوصات، لا بمجرد بدء التنزيل.
9. عند تحديث إصدار الأصول، تنزيل الإصدار الجديد في مساحة منفصلة ثم تبديله ذريًا بعد التحقق؛ لا تحذف الإصدار السابق قبل نجاح الجديد.

ملاحظات:
- المتصفح لا يسمح بتثبيت حزم نظام التشغيل على الهاتف. لذلك هذا المسار يهيئ نسخة المتصفح من المحرك فقط.
- لا تعتمد على `localStorage` كدليل على وجود الملفات. يجب التحقق من cache فعليًا وإعادة تنزيل الملفات المفقودة.
- إذا لم تتوفر مساحة أو ذاكرة كافية، اعرض سببًا واضحًا وخيار استخدام محرك الخادم بعد موافقة المستخدم.
- لا تستخدم CDN احتياطيًا بصمت؛ فشل تنزيل أصل من نطاق الفلقي يجب أن يظهر كخطأ إعداد واضح.

## 5. محركات الخادم — النسخة الكاملة والمجانية

- Tesseract مع ara/eng هو المحرك الأساسي الإلزامي في الصورتين.
- تثبيت الإصدارات المعروفة في Docker، والتحقق أثناء البناء من `tesseract --list-langs` ووجود ara/eng والخطوط المطلوبة.
- PaddleOCR يبقى محركًا اختياريًا في صورة full بسبب حجمه ومتطلباته؛ لا تجعل تثبيته شرطًا لبدء الخدمة المجانية.
- لا تتطلب EasyOCR/Surya/Muharaf أو أي عامل منفصل مفتاحًا مدفوعًا لتشغيل الأساس. لا تعرض ميزة كمتاحة ما لم يجتز محركها health check.
- endpoint الجاهزية يعيد لكل محرك: الاسم، الإصدار، اللغات، مكان التنفيذ (browser/server)، الحالة، والميزات المدعومة. لا يعيد أسرارًا أو مسارات حساسة.
- فشل محرك اختياري لا يعطل Tesseract ولا يمنع فتح البرنامج.

## 6. سياسة الاعتماديات والترخيص

- كل مكتبة وأصل WASM ونموذج OCR وخط يجب أن يكون له إصدار مثبت، مصدر تنزيل معروف، SHA-256، ترخيص، وإشعار حقوق.
- لا تستخدم روابط floating مثل `4.x` في إصدار إنتاجي.
- أنشئ manifest قابلًا لإعادة التوليد، ولا تكتب قائمة إصدارات يدويًا في أكثر من مكان.
- لا تُضمّن أسرار API أو مفاتيح خدمات مدفوعة في الواجهة أو manifest.
- لا تعتمد على خدمات Google/Microsoft/AWS أو OCR SaaS أو PDF SaaS للوظائف الأساسية.
- لا تضف مكتبة بديلة إذا كانت وظيفة قائمة تؤدي الغرض؛ أي استبدال يحتاج benchmark وقرارًا موثقًا.
- يجب تدقيق تراخيص أوزان النماذج والخطوط والملفات الثنائية بشكل مستقل عن ترخيص مكتبة Python/JavaScript.

## 7. ترتيب التنفيذ وبوابات القبول

| المرحلة | العمل | شرط القبول |
|---|---|---|
| A — الجرد | تحديث `ENGINE_CAPABILITY_INVENTORY.md` بإصدارات ومصادر الأصول الفعلية | كل مكوّن مصنف: موجود/اختياري/غير موجود/غير متحقق |
| B — manifest | إنشاء manifest للأصول المثبتة والبصمات | اختبار يرفض ملفًا مفقودًا أو hash غير مطابق |
| C — استضافة الأصول | نقل Tesseract.js وara/eng وأي WASM مطلوب إلى نطاق الفلقي | لا طلبات CDN خارجية في مسار OCR الأساسي |
| D — الإعداد الأول | شاشة إعداد، تقدم تنزيل، تحقق وتخزين دائم | جهاز/متصفح نظيف يثبت مرة واحدة ويعيد الاستخدام بعد إغلاق المتصفح |
| E — صحة الخادم | فحص Tesseract وara/eng والخطوط ونسخ المحركات | health report يميز الأساسي عن الاختياري |
| F — OCR موحد | توحيد استدعاء OCR في الواجهة مع واجهة الخادم بعد موافقة صريحة | نفس عقد النتيجة (نص، bbox، ثقة، لغة، محرك) مع اختبار الإحداثيات |
| G — تحرير الممسوح | ربط نتائج OCR بمحرر المناطق/السطور والجداول الموجود | تعديل عدة مناطق، حفظ PDF جديد، إعادة فتحه، وفحص بصري |
| H — إصدار | بناء full/free وفحص الترخيص والاعتماديات | كل الاختبارات ناجحة؛ لا أسرار ولا OCR خارجي مفعل |

لا تنتقل مرحلة إلى التالية بمجرد نجاح lint أو syntax. يجب حفظ نتائج CI وروابط التشغيل ونتيجة الاختبار على corpus.

## 8. اختبارات عدم التكرار المطلوبة

- اختبار أن manifest لا يحتوي أصلًا مكررًا باسم/إصدار مختلف دون مبرر.
- اختبار أن كل URL لملفات OCR الأساسية يبدأ من نطاق الفلقي.
- اختبار أن حذف cache يؤدي إلى إعادة تنزيل الملفات بدل اعتبار الجهاز جاهزًا.
- اختبار إعادة فتح التطبيق بعد الإعداد مع تعطيل CDN الخارجي؛ يجب أن يعمل OCR من cache.
- اختبار انقطاع الشبكة أثناء تنزيل ملف واستكماله.
- اختبار أن فشل PaddleOCR لا يعطل Tesseract.
- اختبار أن وضع `OCR_LOCAL_ONLY=true` يمنع كل مسارات OCR الخارجية.
- اختبار أن واجهة OCR لا ترفع الملف إلى الخادم إلا بعد موافقة صريحة.
- اختبار OCR عربي/إنجليزي على عينات اصطناعية، ثم اختبار مراجعة يدوية على PDF ممسوح حقيقي بموافقة صاحبه.
- اختبار تحرير أكثر من منطقة في الصفحة، وحفظ نسخة جديدة، وإعادة فتحها، والتحقق من عدم تغير المناطق خارج نطاق التعديل.

## 9. تعريف «مستقل ومجاني»

يعد البرنامج مستوفيًا للهدف عندما يستطيع المستخدم تشغيل الوظائف الأساسية دون تسجيل لدى طرف ثالث، ودون مفتاح API مدفوع، ودون اشتراك، وتكون جميع ملفات التشغيل المطلوبة موزعة من نطاق الفلقي أو ضمن حزمة الخادم. قد تبقى بعض الميزات المتقدمة اختيارية بسبب حجم النماذج أو موارد الجهاز، لكن يجب وصفها بوضوح وعدم عرضها كأنها متاحة قبل التحقق.

هذه الخطة لا تعني أن كل البنود منفذة الآن. حالة كل مرحلة يجب أن تتبع الكود واختبارات CI الفعلية، لا التوثيق وحده.
## 10. Implementation progress — 2026-12-29

PR #87 now contains `scripts/build_browser_ocr_assets.mjs`. It downloads pinned Tesseract.js 5.1.1, Tesseract.js-core 5.1.1, and the Arabic/English `@tesseract.js-data` 1.0.0 npm archives; verifies each archive's SHA-512 SRI before extraction; copies only the required browser files and license notices; and generates `static/runtime-manifest.json` with byte sizes and SHA-256 for every emitted asset.

The `frontend-static` CI job runs this builder, and the GitHub Pages deployment workflow runs it before uploading the site artifact. This avoids committing large binary model files through the GitHub contents API and makes the same-origin asset bundle reproducible during CI/deployment.

**Not complete yet:** the generated bundle is not yet wired into `index.html`; the browser still loads Tesseract.js and language data from external hosts. The generated manifest is a build artifact, not yet consumed by a verified first-run installer. The candidate `4.0.0_best_int` language files must be accuracy/performance-compared with the current `4.0.0_best` data before the runtime switches to them. A clean-browser test with external network access blocked is still required. Do not mark stages B–D complete until those integration and offline acceptance tests pass.
## 11. Implementation progress — 2026-12-30

The browser OCR bundle is now connected to the Tesseract.js call sites on PR #87:

- browser-ocr-runtime.js loads the generated same-origin manifest, validates every emitted asset's byte length and SHA-256 digest, and downloads assets from the application's own origin.
- Assets are staged in a versioned Cache Storage namespace and promoted only after the full set has downloaded and passed integrity checks. The manifest is retained in Cache Storage so a previously installed runtime can be resolved while offline.
- sw.js serves the verified OCR asset cache before the general app-shell cache.
- index.html loads the Tesseract.js bundle, worker, core/WASM files, and Arabic/English trained data from static/vendor/ocr/. The Tesseract creation paths use explicit local worker/core/language paths; the former Tesseract.js CDN and tessdata.projectnaptha.com fallback paths have been removed.
- The manifest checker now guards the runtime wiring and rejects regressions that reintroduce the external Tesseract hosts or implicit remote worker defaults.

**Validation still pending:** CI must pass on the updated head. The browser test must confirm actual OCR works after the cache is populated, then repeat in a clean browser session with external network access blocked. The optional PaddleOCR adapter still has separate dependencies and is not covered by the Tesseract same-origin change. The 4.0.0_best_int language files also remain a candidate and have not been declared accuracy-equivalent to 4.0.0_best. Do not mark offline acceptance complete or merge PR #87 until these checks pass.