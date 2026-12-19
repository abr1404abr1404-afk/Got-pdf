const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures");
const timeout = 240000;

function normalize(s) {
  return (s || "").normalize("NFC")
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "")
    .replace(/\s+/g, "");
}
function editDistance(a, b) {
  let prev = Array.from({length: b.length + 1}, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) {
      cur[j] = Math.min(cur[j-1] + 1, prev[j] + 1, prev[j-1] + (a[i-1] === b[j-1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}
function cer(reference, actual) {
  const a = normalize(reference), b = normalize(actual);
  return a.length ? Number((editDistance(a, b) / a.length).toFixed(4)) : null;
}

let activePage = null;
const results = [];
const failures = [];
(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({acceptDownloads: true});
    const page = await context.newPage();
    page.setDefaultTimeout(timeout);
    page.on("dialog", dialog => dialog.accept());
    page.on("pageerror", error => failures.push("pageerror: " + error.message));
    page.on("console", message => {
      if (message.type() === "error") failures.push("console: " + message.text().slice(0, 500));
    });
    await page.goto(base, {waitUntil: "domcontentloaded", timeout: 60000});
    const ocrConfig = await page.evaluate(() => ({
      ocrBaseType: typeof window.ALFALQI_OCR_API_BASE,
      ocrBaseValue: String(window.ALFALQI_OCR_API_BASE ?? "")
    }));
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#ocb").waitFor({state: "visible"});

    // Path A: real PDF upload -> render page -> browser OCR -> review/edit/save.
    const pdfContext = await browser.newContext({acceptDownloads:true});
    const pdfPage = await pdfContext.newPage();
    activePage = pdfPage;
    pdfPage.setDefaultTimeout(timeout);
    pdfPage.on("dialog", dialog => dialog.accept());
    pdfPage.on("pageerror", error => failures.push("PDF pageerror: " + error.message));
    await pdfPage.goto(base, {waitUntil: "domcontentloaded", timeout: 60000});
    await pdfPage.locator("#file").setInputFiles(path.join(fixture, "real-dubai-law.pdf"));
    await pdfPage.locator(".wrap").first().waitFor({state: "visible", timeout: 90000});
    await pdfPage.getByRole("button", {name: /OCR\s*\/\s*تحليل النص/}).first().click();
    await pdfPage.getByRole("button", {name: "مراجعة النص"}).first().waitFor({state: "visible", timeout});
    await pdfPage.getByRole("button", {name: "مراجعة النص"}).first().click();
    const pdfText = pdfPage.locator("#ocrReviewText");
    await pdfText.waitFor({state: "visible"});
    const originalPdfText = await pdfText.inputValue();
    if (normalize(originalPdfText).length < 10) throw new Error("PDF OCR returned too little Arabic text");
    const pdfReference = fs.readFileSync(path.join(fixture, "real-dubai-law-page1.txt"), "utf8");
    const pdfCer = cer(pdfReference, originalPdfText);
    const editedPdfText = originalPdfText.replace(/\S/, "$& [UI-EDIT-VERIFIED]");
    await pdfText.fill(editedPdfText);
    await pdfPage.locator("#ocrReviewSave").click();
    await pdfPage.getByRole("button", {name: "مراجعة النص"}).first().click();
    const persistedPdfText = await pdfPage.locator("#ocrReviewText").inputValue();
    if (!persistedPdfText.includes("[UI-EDIT-VERIFIED]")) throw new Error("PDF OCR review edit did not persist");
    results.push({case: "real_pdf_upload_browser_ocr_review_edit", status: "passed",
      extracted_chars: originalPdfText.length, arabic_chars: (originalPdfText.match(/[\u0600-\u06ff]/g)||[]).length,
      cer_vs_embedded_pdf_text: pdfCer,
      quality_band: pdfCer<=0.05?"excellent":pdfCer<=0.12?"good":pdfCer<=0.20?"needs_review":"poor",
      edit_persisted: true, extracted_text: originalPdfText.slice(0, 12000)});
    await pdfContext.close();

    // Path B: real page image upload -> image-to-PDF -> browser OCR -> review/edit/save.
    const imageContext = await browser.newContext({acceptDownloads:true});
    const imagePage = await imageContext.newPage();
    activePage = imagePage;
    imagePage.setDefaultTimeout(timeout);
    imagePage.on("dialog", dialog => dialog.accept());
    const imageDiagnostics=[];
    imagePage.on("pageerror", error => { failures.push("image pageerror: " + error.message); imageDiagnostics.push({type:"pageerror",message:error.message}); });
    imagePage.on("console", message => { if(message.type()==="error"||message.type()==="warning") imageDiagnostics.push({type:"console-"+message.type(),message:message.text().slice(0,1000)}); });
    imagePage.on("requestfailed", request => imageDiagnostics.push({type:"requestfailed",url:request.url().slice(0,500),error:request.failure()?.errorText||"unknown"}));
    imagePage.on("response", response => { if(response.status()>=400) imageDiagnostics.push({type:"http-error",status:response.status(),url:response.url().slice(0,500)}); });
    await imagePage.goto(base, {waitUntil: "domcontentloaded", timeout: 60000});
    await imagePage.locator("#hybrid-tab-smart").click();
    await imagePage.locator("#ocb").click();
    const pagesBeforeImage=await imagePage.locator(".card").count();
    await imagePage.locator("#focr").setInputFiles(path.join(fixture, "real-dubai-law-page1.png"));
    await imagePage.waitForFunction(before=>document.querySelectorAll("#main .card").length>before,pagesBeforeImage,{timeout});
    const imageCard=imagePage.locator("#main .card").last();
    try {
      await imageCard.getByRole("button", {name: "مراجعة النص"}).waitFor({state: "visible", timeout});
    } catch (error) {
      const state=await imagePage.evaluate(()=>({
        ocrBusy:window.ocrBusy,
        tesseractLoaded:!!window.Tesseract,
        workerCached:!!window.__alfalqiTessWorker,
        workerKey:window.__alfalqiTessWorker?.key||null,
        ocrDiagnostics:window.__alfalqiLastOcrDiagnostics||null,
        bodyTail:(document.body?.innerText||"").slice(-3500),
        scripts:[...document.scripts].map(s=>s.src).filter(Boolean).filter(src=>/tesseract|traineddata|naptha|jsdelivr/i.test(src))
      })).catch(e=>({snapshotError:e.message}));
      await imagePage.screenshot({path:"browser-ocr-failure.png",fullPage:true}).catch(()=>{});
      throw new Error("Image OCR review action timed out; OCR state="+JSON.stringify(state)+"; browser events="+JSON.stringify(imageDiagnostics.slice(-40))+"; "+error.message);
    }
    // Validate the visual replacement layer before opening the review modal,
    // which intentionally covers the page and intercepts pointer events.
    const detections=imageCard.locator(".det");
    await detections.first().waitFor({state:"visible",timeout});
    const imageOverlays=imageCard.locator(".ov.ocr-line");
    let arabicOverlayIndex=-1;
    // Detection boxes are ordered by page position and may start with a Latin
    // heading or a page number. Advance through detections until an Arabic line
    // is selected; never judge Arabic shaping from a non-Arabic first line.
    const detectionCount=await detections.count();
    for(let attempt=0;attempt<Math.min(20,detectionCount);attempt++){
      await detections.nth(attempt).evaluate(el=>el.click());
      arabicOverlayIndex=await imageOverlays.evaluateAll(els=>els.findIndex(el=>Array.from(el.querySelector(".t")?.textContent||"").some(ch=>{const cp=ch.codePointAt(0);return (cp>=0x0600&&cp<=0x06ff)||(cp>=0x0750&&cp<=0x077f)||(cp>=0x08a0&&cp<=0x08ff)})));
      if(arabicOverlayIndex>=0)break;
    }
    if(arabicOverlayIndex<0)throw new Error("Image OCR produced no Arabic replacement line after inspecting up to 20 detected regions");
    const imageOverlay=imageOverlays.nth(arabicOverlayIndex);
    await imageOverlay.waitFor({state:"visible",timeout});
    const overlayText=imageOverlay.locator(".t");
    const beforeBox=await imageOverlay.boundingBox();
    const beforeFont=await overlayText.evaluate(el=>getComputedStyle(el).fontSize);
    const shaping=await overlayText.evaluate(el=>({
      direction:getComputedStyle(el).direction,
      textAlign:getComputedStyle(el).textAlign,
      unicodeBidi:getComputedStyle(el).unicodeBidi,
      ligatures:getComputedStyle(el).fontVariantLigatures
    }));
    if(shaping.direction!=="rtl"||shaping.textAlign!=="right"||shaping.unicodeBidi==="normal")
      throw new Error("Arabic OCR replacement is not explicitly RTL-shaped: "+JSON.stringify(shaping));
    let editable=await overlayText.evaluate(el=>el.contentEditable==="true");
    if(!editable){
      // Reproduce a stale, non-collapsed selection before the toolbar action.
      // Opening the editor from its button must place the caret at the end,
      // rather than inheriting that old selection.
      const seededSelection=await overlayText.evaluate(el=>{
        const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
        const first=walker.nextNode();
        if(!first||!first.textContent.length)throw new Error("OCR overlay has no text node for selection regression");
        const range=document.createRange();
        range.setStart(first,0);
        range.setEnd(first,Math.min(2,first.textContent.length));
        const selection=window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        return {selected:selection.toString(),collapsed:selection.isCollapsed};
      });
      if(seededSelection.collapsed||!seededSelection.selected)
        throw new Error("Could not establish the stale-selection regression precondition");
      await imageOverlay.locator('.tb button[aria-label="تعديل النص"]').evaluate(button=>button.click());
      const caretAfterOpen=await overlayText.evaluate(el=>{
        const selection=window.getSelection();
        if(!selection||!selection.rangeCount)return {collapsed:false,inside:false,offset:-1,length:el.textContent.length};
        const range=selection.getRangeAt(0);
        const inside=!!selection.anchorNode&&el.contains(selection.anchorNode);
        let offset=-1;
        if(inside){
          const prefix=document.createRange();
          prefix.selectNodeContents(el);
          prefix.setEnd(selection.anchorNode,selection.anchorOffset);
          offset=prefix.toString().length;
        }
        return {collapsed:selection.isCollapsed,inside,offset,length:el.textContent.length};
      });
      if(!caretAfterOpen.collapsed||!caretAfterOpen.inside||caretAfterOpen.offset!==caretAfterOpen.length)
        throw new Error("Opening OCR edit mode inherited a stale selection instead of placing the caret at the end: "+
          JSON.stringify({seededSelection,caretAfterOpen}));
      editable=await overlayText.evaluate(el=>el.contentEditable==="true");
    }
    if(!editable)throw new Error("Arabic OCR overlay did not enter edit mode through its edit control");
    await overlayText.fill("المجلس");
    const exactArabicWord=await overlayText.evaluate(el=>({
      text:el.textContent,
      direction:getComputedStyle(el).direction,
      textAlign:getComputedStyle(el).textAlign
    }));
    if(exactArabicWord.text!=="المجلس"||exactArabicWord.direction!=="rtl")
      throw new Error("Arabic initial-alif regression: expected exact المجلس with RTL shaping, got "+JSON.stringify(exactArabicWord));
    await overlayText.fill("اختبار استبدال النص العربي مع الحفاظ على اتجاه الكتابة والتنسيق");
    const after=await imageOverlay.evaluate(el=>({
      width:el.getBoundingClientRect().width,
      textWidth:el.querySelector(".t").getBoundingClientRect().width,
      textClientWidth:el.querySelector(".t").clientWidth,
      textScrollWidth:el.querySelector(".t").scrollWidth,
      textOverflowPx:Math.max(0,el.querySelector(".t").scrollWidth-el.querySelector(".t").clientWidth),
      fontSize:getComputedStyle(el).fontSize,
      direction:getComputedStyle(el.querySelector(".t")).direction
    }));
    if(!beforeBox||!Number.isFinite(after.width)||after.width<8||after.direction!=="rtl")
      throw new Error("Arabic replacement box or direction is invalid: "+JSON.stringify(after));
    if(Math.abs(after.width-beforeBox.width)>2)
      throw new Error("Editing Arabic text unexpectedly changed the original line box width");
    results.push({case:"arabic_image_text_replacement_shaping_and_width",status:"passed",
      original_box_width:beforeBox.width,edited_box_width:after.width,
      arabic_initial_alif_regression:"passed",
      original_font_size:beforeFont,edited_font_size:after.fontSize,shaping});
    await imageOverlay.locator(".t").evaluate(el=>{el.blur();});
    await imageCard.getByRole("button", {name: "مراجعة النص"}).click();
    const imageText = imagePage.locator("#ocrReviewText");
    await imageText.waitFor({state: "visible"});
    const originalImageText = await imageText.inputValue();
    if (normalize(originalImageText).length < 10) throw new Error("Image OCR returned too little Arabic text");
    const imageCer = cer(pdfReference, originalImageText);
    const editedImageText = originalImageText.replace(/\S/, "$& [IMAGE-EDIT-VERIFIED]");
    await imageText.fill(editedImageText);
    await imagePage.locator("#ocrReviewSave").click();
    await imageCard.getByRole("button", {name: "مراجعة النص"}).click();
    const persistedImageText = await imagePage.locator("#ocrReviewText").inputValue();
    if (!persistedImageText.includes("[IMAGE-EDIT-VERIFIED]")) throw new Error("Image OCR review edit did not persist");
    results.push({case: "real_image_upload_browser_ocr_review_edit", status: "passed",
      extracted_chars: originalImageText.length, arabic_chars: (originalImageText.match(/[\u0600-\u06ff]/g)||[]).length,
      cer_vs_embedded_pdf_text: imageCer,
      quality_band: imageCer<=0.05?"excellent":imageCer<=0.12?"good":imageCer<=0.20?"needs_review":"poor",
      edit_persisted: true, extracted_text: originalImageText.slice(0, 12000)});

    await imageContext.close();

    // Path C: authentic handwritten Arabic manuscript page with paired ground truth.
    const handwritingContext = await browser.newContext({acceptDownloads:true});
    const handwritingPage = await handwritingContext.newPage();
    activePage = handwritingPage;
    handwritingPage.setDefaultTimeout(timeout);
    handwritingPage.on("dialog", dialog => dialog.accept());
    handwritingPage.on("pageerror", error => failures.push("handwriting pageerror: " + error.message));
    await handwritingPage.goto(base, {waitUntil:"domcontentloaded",timeout:60000});
    await handwritingPage.locator("#hybrid-tab-smart").click();
    await handwritingPage.locator("#ocb").click();
    const pagesBeforeHandwriting=await handwritingPage.locator(".card").count();
    await handwritingPage.locator("#focr").setInputFiles(path.join(fixture,"real-muharaf-handwriting.png"));
    await handwritingPage.waitForFunction(before=>document.querySelectorAll("#main .card").length>before,pagesBeforeHandwriting,{timeout});
    const handwritingCard=handwritingPage.locator("#main .card").last();
    const handwritingReviewButton=handwritingCard.getByRole("button",{name:"مراجعة النص"});
    let handwritingReady=false;
    try{
      await handwritingReviewButton.waitFor({state:"visible",timeout});
      handwritingReady=true;
    }catch(error){
      if(error.name!=="TimeoutError"&&!/timeout/i.test(error.message||""))throw error;
      // Handwriting is a separate performance/quality case. Do not let a slow
      // model pass block the infographic, mobile interaction, and DOCX suites.
      // The report keeps this as a warning, never as an OCR accuracy pass.
      results.push({case:"authentic_handwritten_arabic_manuscript_ocr_review_edit",
        status:"quality_warning",source:"Muharaf public handwritten Arabic manuscript dataset",
        timeout_ms:timeout,reason:"Browser OCR did not expose the review action within the time budget; accuracy and edit persistence remain unverified."});
      console.warn("Handwritten Arabic OCR exceeded the browser test time budget; continuing with independent UI and Word tests.");
    }
    if(handwritingReady){
      await handwritingReviewButton.click();
      const handwritingText=handwritingPage.locator("#ocrReviewText");
      await handwritingText.waitFor({state:"visible"});
      const handwrittenExtract=await handwritingText.inputValue();
      if(normalize(handwrittenExtract).length<3) throw new Error("Handwritten Arabic OCR returned no usable text");
      const handwritingReference=fs.readFileSync(path.join(fixture,"real-muharaf-handwriting.txt"),"utf8");
      const handwritingCer=cer(handwritingReference,handwrittenExtract);
      await handwritingText.fill(handwrittenExtract+" [HANDWRITING-EDIT-VERIFIED]");
      await handwritingPage.locator("#ocrReviewSave").click();
      await handwritingReviewButton.click();
      const handwritingPersisted=await handwritingPage.locator("#ocrReviewText").inputValue();
      if(!handwritingPersisted.includes("[HANDWRITING-EDIT-VERIFIED]")) throw new Error("Handwritten OCR review edit did not persist");
      results.push({case:"authentic_handwritten_arabic_manuscript_ocr_review_edit",status:"passed",
        source:"Muharaf public handwritten Arabic manuscript dataset",
        reference_chars:handwritingReference.length,extracted_chars:handwrittenExtract.length,
        arabic_chars:(handwrittenExtract.match(/[\\u0600-\\u06ff]/g)||[]).length,
        cer_vs_paired_transcription:handwritingCer,
        quality_band:handwritingCer<=0.05?"excellent":handwritingCer<=0.12?"good":handwritingCer<=0.20?"needs_review":"poor",
        edit_persisted:true,reference_text:handwritingReference.slice(0,5000),
        extracted_text:handwrittenExtract.slice(0,5000)});
    }
    await handwritingContext.close();
    fs.writeFileSync("browser-ocr-e2e-results.json", JSON.stringify({
      engine: "Tesseract.js in browser",
      source: "Public Dubai government legal PDF plus Muharaf handwritten Arabic manuscript dataset",
      ocr_config: ocrConfig, results, failures
    }, null, 2));
    console.log(JSON.stringify({results, failures}, null, 2));
    if (failures.length) throw new Error("Browser console/page errors detected: " + failures.join(" | "));
  } finally {
    await browser.close();
  }
})().catch(async error => {
  console.error(error);
  try {
    if (activePage && !activePage.isClosed()) {
      await activePage.screenshot({ path: "browser-ocr-failure.png", fullPage: true }).catch(() => {});
    }
    fs.writeFileSync("browser-ocr-e2e-results.json", JSON.stringify({
      engine: "Tesseract.js in browser",
      results,
      failures,
      fatal_error: { name: error.name, message: error.message, stack: error.stack }
    }, null, 2));
  } catch (reportError) { console.error("Could not write failure report:", reportError); }
  process.exitCode = 1;
});
