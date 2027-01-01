# المكتبات المحلية المضمّنة

هذه النسخ مثبتة داخل المستودع كي يعمل عارض PDF الأساسي وأدوات التصدير دون تنزيل مكتبات JavaScript من CDN. لا يعني ذلك أن التطبيق كله أصبح بلا اتصال: نماذج OCR والخطوط وخدمات Google وبعض الخدمات الاختيارية ما زالت خارجية.

| المكتبة | الإصدار | الملفات | الترخيص | المصدر |
|---|---:|---|---|---|
| PDF.js | 3.11.174 | `pdfjs-3.11.174/pdf.min.js`, `pdfjs-3.11.174/pdf.worker.min.js` | Apache-2.0 (نسخة الترخيص بجوار الملفات) | [CDNJS](https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/), [المصدر](https://github.com/mozilla/pdf.js/tree/v3.11.174) |
| pdf-lib | 1.17.1 | `pdf-lib-1.17.1/pdf-lib.min.js` | MIT (`pdf-lib-1.17.1/LICENSE.md`) | [CDNJS](https://cdnjs.cloudflare.com/ajax/libs/pdf-lib/1.17.1/), [المصدر](https://github.com/Hopding/pdf-lib/tree/v1.17.1) |
| JSZip | 3.10.1 | `jszip-3.10.1/jszip.min.js` | MIT (`jszip-3.10.1/LICENSE.markdown`) | [CDNJS](https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/), [المصدر](https://github.com/Stuk/jszip/tree/v3.10.1) |

## SHA-256 للملفات المضمّنة

```text
5b5799e6f8c680663207ac5b42ee14eed2a406fa7af48f50c154f0c0b1566946  pdfjs-3.11.174/pdf.min.js
feabdf309770ed24bba31a5467836cdc8cf639c705af27d52b585b041bb8527b  pdfjs-3.11.174/pdf.worker.min.js
0f9a5cad07941f0826586c94e089d89b918c46e5c17cf2d5a3c6f666e3bc694f  pdf-lib-1.17.1/pdf-lib.min.js
acc7e41455a80765b5fd9c7ee1b8078a6d160bbbca455aeae854de65c947d59e  jszip-3.10.1/jszip.min.js
```

تُتحقق البصمات آليًا في `tests/ui/service-worker-offline.test.mjs`. يجب تحديث هذه القائمة والاختبار معًا عند ترقية أي مكتبة، ومراجعة الترخيص والإصدار قبل الاستبدال.
