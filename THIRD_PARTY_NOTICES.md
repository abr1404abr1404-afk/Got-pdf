# إشعارات المكونات الخارجية

هذا سجل أولي للمكونات الموجودة والمرشحة، وليس إقرارًا باكتمال تدقيق التراخيص. يجب تحديثه وفق الإصدارات والحزم وملفات WASM والاعتمادات العابرة الفعلية قبل كل إصدار.

## ترخيص المشروع

- المشروع: الفلقي PDF.
- الترخيص المستهدف لهذه المرحلة: GNU Affero General Public License v3.0 فقط (AGPL-3.0-only).
- النص الكامل: [LICENSE](./LICENSE).
- يجب إتاحة الشيفرة المصدرية المقابلة للنسخة المنشورة وفق متطلبات الترخيص.

## المكونات الحالية والمرشحة — ليست كلها مضافة

| المكون | الدور | الترخيص المعروف مبدئيًا | الحالة |
|---|---|---|---|
| PDF.js | عرض PDF والبحث وطبقة النص | Apache-2.0 | موجود؛ يلزم تثبيت النسخة والتحقق من الأصول |
| pdf-lib | إنشاء PDF والصفحات والنماذج والعناصر المضافة | MIT | موجود؛ لا يحرر النصوص العادية الموجودة داخل الصفحة |
| PyMuPDF | معالجة PDF وOCR/تحويل في الخلفية | AGPL-3.0 أو ترخيص تجاري بحسب التوزيع | موجود حسب البنية السابقة؛ تحقق من طريقة التثبيت والترخيص |
| Tesseract.js | OCR في المتصفح | Apache-2.0 | موجود/ضمن البنية السابقة؛ ثبّت نسخة المحرك وملفات اللغة |
| OpenCV.js | معالجة الصور | Apache-2.0 مع تفاصيل بناء وتبعيات | موجود/ضمن البنية السابقة؛ راجع build المحدد |
| Konva.js | تحريك عناصر الفلقي المضافة | MIT | مرشح؛ لم يُضف بعد |
| Fontkit | قراءة الخطوط وقياسها وتضمينها | MIT | مرشح؛ يحتاج shaping عربي مستقل |\n| Google Fonts Arabic catalogue (20 families) | خطوط بديلة للعرض والتحرير وتضمين الخط عند توفره | SIL Open Font License 1.1 لكل عائلة | يُحمّل حسب الحاجة من مستودع google/fonts؛ راجع القائمة والمصدر أدناه |
| HarfBuzz | تشكيل الحروف العربية والنصوص المعقدة | MIT | مرشح؛ افحص نسخة WASM وتبعياتها |
| PDFium | محرك عرض ومعالجة منخفض المستوى | BSD-style مع تراخيص متعددة للتبعيات المضمنة | مرشح للتقييم؛ افحص كل binary وbuild |
| qpdf | التحويل البنيوي وفحص PDF | Apache-2.0 | مرشح؛ ليس عارضًا أو محرر فقرات |
| MuPDF.js | معالجة وعرض واستخراج PDF عبر WASM | AGPL-3.0 أو ترخيص تجاري | بديل للمقارنة فقط؛ لم يُعتمد |

## BentoPDF EditCore — نسخة تقييم معزولة

يوجد snapshot تجريبي معزول من EditCore، وليس fork للتطبيق أو اعتماداً على كامل BentoPDF. يُحمّل هذا المحرك اختيارياً فقط عند فتح `edit-pdf-text.html` لتحرير النص الأصلي؛ لا يُحمّل في مسار العرض الأساسي. ملف PDF يبقى داخل المتصفح. هذا المحرر تجريبي، ولا يُعد دعم العربية/RTL معتمداً قبل اجتياز اختبارات الحفظ وإعادة الفتح والبحث.

- المصدر: https://github.com/alam00000/bentopdf
- الإصدار/المراجعة المثبتة في `vendor/bentopdf-editcore/editcore/engine-version.js`: `f1d685bcf607c904f0c6fb385e8048974a2bc8b0` (v2.8.12، 2026-11-19).
- الترخيص upstream: AGPL-3.0؛ راجع [LICENSE](./LICENSE) للمشروع. هذا السجل لا يغني عن مراجعة قانونية للتوزيع.
- ملفات EditCore المطابقة بايتياً للمصدر في تلك المراجعة: `app.js`, `shadingsurgery.js`, `streamsplice.js`, `tagsurgery.js`, `type3surgery.js`, و`utils/freetext-script.ts` (نسخة محلية باسم `freetext-script.js`).
- `core.js` و`engine-loader.js` نسختان معدلتان محلياً؛ يجب مراجعة الفروق عند تحديث upstream.
- `engine-version.js` ملف provenance محلي يثبت المراجع ولا يُنسب إلى upstream.
- محمّل PDFium يشير إلى https://github.com/alam00000/bentopdf-pdfium-viewer عند commit `3f6b6114b166760de18923d9e737932a5c0adbcb`. مستودع المحرك منفصل وترخيصه AGPL-3.0 وفق ملف LICENSE الخاص به.
- لا تُحمّل ملفات PDFium أو EditCore تلقائياً في مسار العرض الأساسي؛ تُحمّل اختيارياً عند دخول محرر النص الأصلي. يجب إبقاء الإصدارات مثبتة، واختبار ملفات WASM والاعتمادات، وتوفير المصدر المقابل وإشعارات AGPL-3.0 المطلوبة.
- طبقة Alfalqi الجديدة `pdf_overlay_render_plan.py` مستقلة ولا تستورد هذه الملفات.

هذا snapshot للتقييم فقط. لا يعني أنه اجتاز اختبارات أمان أو توافق أو تحرير عربي أصلي، ولا أن جميع مكونات PDFium الثنائية وتبعياتها قد دُققت بالكامل.

## بوابة الإصدار

- [ ] استخراج قائمة فعلية من import maps وCDN وملفات Python وDocker وWASM.
- [ ] تثبيت أرقام الإصدارات وhashes لكل حزمة وملف ثنائي.
- [ ] مراجعة تراخيص الاعتمادات العابرة وملفات البيانات والخطوط والنماذج.
- [ ] حفظ ملفات LICENSE وNOTICE المطلوبة لكل مكون.
- [ ] إضافة رابط واضح للمصدر والترخيص داخل واجهة التطبيق.
- [ ] التحقق من مصدر الشيفرة المقابلة لكل نسخة منشورة.
- [ ] مراجعة بشرية نهائية قبل إعلان الامتثال.

وجود هذا السجل لا يعني اكتمال تدقيق التراخيص أو أن جميع المرشحين قد أُضيفوا إلى البرنامج.


## خطوط عربية مفتوحة — مكتبة محرر النص الأصلي

يحتوي محرر النص الأصلي على قائمة من 44 عائلة خطوط عربية من مستودع [google/fonts](https://github.com/google/fonts)، وجميع العائلات المدرجة في بيانات Google Fonts تحمل ترخيص SIL Open Font License (OFL). تُحمّل ملفات TTF من مساراتها داخل المستودع عند بدء المحرر أو عند اختيار الخط، لذلك يتطلب أول تحميل اتصالاً بالإنترنت.

العائلات: Amiri، Aref Ruqaa، Cairo، El Messiri، Harmattan، IBM Plex Sans Arabic، Lateef، Mada، Markazi Text، Mirza، Noto Kufi Arabic، Noto Naskh Arabic، Noto Sans Arabic، Readex Pro، Reem Kufi، Scheherazade New، Tajawal، Vazirmatn، Kufam، Rubik، Almarai، Alexandria، Alkalami، Amiri Quran، Badeen Display، Baloo Bhaijaan 2، Beiruti، Blaka، Changa، Fustat، Gulzar، Jomhuria، Katibeh، Lalezar، Lemonada، Marhey، Noto Nastaliq Urdu، Rakkas، Ruwudu، Zain، Qahiri، Vibes، Parastoo، Playpen Sans Arabic.

- المصدر: https://github.com/google/fonts
- فهرس العائلات وملفاتها: `vendor/bentopdf-editcore/editcore/app.js` في `ARABIC_FONT_LIBRARY`.
- بيانات الترخيص: ملف `METADATA.pb` وملف `OFL.txt` داخل مجلد كل عائلة في مستودع Google Fonts.
- أمثلة بيانات المصدر والترخيص: [Noto Kufi Arabic metadata](https://github.com/google/fonts/blob/main/ofl/notokufiarabic/METADATA.pb)، [Amiri metadata](https://github.com/google/fonts/blob/main/ofl/amiri/METADATA.pb).

يجب تثبيت مراجعة مستودع الخطوط ونسخ ملفات OFL المطابقة إلى حزمة الإصدار قبل إصدار production إذا كان المطلوب ضمان إعادة إنتاج الأصول دون الاعتماد على فرع upstream متغير. هذه المكتبة حالياً تحميل شبكي حسب الحاجة وليست ملفات خطوط مضمّنة داخل مستودع الفلقي PDF.
