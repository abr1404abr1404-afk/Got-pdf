const { chromium } = require("playwright");
const fs = require("node:fs");

const base = process.env.APP_URL || "http://127.0.0.1:4173";

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 },
      userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    });
    const page = await context.newPage();
    page.on("dialog", dialog => dialog.dismiss());
    page.setDefaultTimeout(180000);
    await page.addInitScript(() => {
      window.confirm = () => false; // Decline optional local history consent deterministically.
      window.claude = { use: async () => null };
    });
        await page.goto(base,{waitUntil:"domcontentloaded",timeout:60000});
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#ocb").click();

    // Build a deterministic portrait infographic with six independently
    // readable Arabic cards. This specifically exercises the 2x3 ROI OCR path.
    const dataUrl = await page.evaluate(() => {
      const canvas=document.createElement("canvas");
      canvas.width=720;canvas.height=1080;
      const ctx=canvas.getContext("2d");
      ctx.fillStyle="#f4faf9";ctx.fillRect(0,0,720,1080);
      ctx.fillStyle="#ffffff";ctx.fillRect(0,0,720,150);
      ctx.fillStyle="#087f72";ctx.font="bold 46px Arial";ctx.textAlign="center";ctx.direction="rtl";
      ctx.fillText("تقرير استراتيجية الواتساب",360,92);
      const labels=["الفئة المستهدفة","الهدف","آلية التنفيذ","الأثر التعليمي","الشواهد التنفيذية","استراتيجية الواتساب للتواصل والتعزيز التعليمي"];
      labels.forEach((label,index)=>{
        const col=index%2,row=Math.floor(index/2);
        const x=35+col*350,y=190+row*285;
        ctx.fillStyle="#ffffff";ctx.fillRect(x,y,315,245);
        ctx.strokeStyle="#0b8276";ctx.lineWidth=5;ctx.strokeRect(x,y,315,245);
        ctx.fillStyle="#087f72";ctx.font="bold 32px Arial";ctx.textAlign="center";ctx.direction="rtl";
        ctx.fillText(label,x+157,y+92);
        ctx.fillStyle="#24333a";ctx.font="24px Arial";
        ctx.fillText("التواصل والتعلم والمشاركة",x+157,y+150);
      });
      return canvas.toDataURL("image/png");
    });
    const buffer=Buffer.from(dataUrl.split(",")[1],"base64");
    await page.locator("#focr").setInputFiles({name:"arabic-infographic-layout-test.png",mimeType:"image/png",buffer});
    await page.getByRole("button",{name:"مراجعة النص"}).first().waitFor({state:"visible",timeout:180000});
    const detectedLines=await page.locator(".det").count();
    await page.locator(".det").first().click();
    // Pin the exact DOM node selected before editing. Playwright's .first()
    // locator is live and can point at a different OCR line after the overlay
    // list changes; that would report a false position regression.
    const initialOverlay=page.locator(".ov.ocr-line").first();
    await initialOverlay.waitFor({state:"visible"});
    await initialOverlay.evaluate(el=>el.setAttribute("data-e2e-selected-overlay","true"));
    const firstOverlay=page.locator('[data-e2e-selected-overlay="true"]');
    const sampledInk=await firstOverlay.locator(".t").evaluate(el=>getComputedStyle(el).color);
    const rgb=sampledInk.match(/\d+/g)?.map(Number)||[];
    if(rgb.length<3||rgb[1]<=rgb[0]||rgb[1]<=rgb[2])
      throw new Error("Original image ink color was not preserved in the OCR replacement style: "+sampledInk);
    fs.mkdirSync("tests/e2e/artifacts",{recursive:true});
    // Compare overlay geometry in page coordinates, not viewport coordinates.
    // Focusing contentEditable may scroll the document to reveal the caret; that
    // changes getBoundingClientRect().y even though the overlay did not move.
    const beforeBox=await firstOverlay.evaluate(el=>{const r=el.getBoundingClientRect(),p=el.closest(".wrap").getBoundingClientRect();return {x:r.x-p.x,y:r.y-p.y,width:r.width,height:r.height}});
    const wrapSize=await firstOverlay.evaluate(el=>{const r=el.closest(".wrap").getBoundingClientRect();return {width:r.width,height:r.height}});
    await firstOverlay.screenshot({path:"tests/e2e/artifacts/infographic-before-edit.png"});
    await firstOverlay.locator('.tb button[aria-label="تعديل النص"]').click();
    const editable=firstOverlay.locator(".t");
    await editable.fill("تقرير استراتيجية الواتساب المعدل");
    const afterBox=await firstOverlay.evaluate(el=>{const r=el.getBoundingClientRect(),p=el.closest(".wrap").getBoundingClientRect();return {x:r.x-p.x,y:r.y-p.y,width:r.width,height:r.height}});
    const editedText=await editable.textContent();
    const afterInk=await editable.evaluate(el=>getComputedStyle(el).color);
    if(!editedText.includes("المعدل"))throw new Error("OCR replacement text was not applied to the overlay");
    if(Math.abs(beforeBox.x-afterBox.x)>2||Math.abs(beforeBox.y-afterBox.y)>2||Math.abs(beforeBox.width-afterBox.width)>2)
      throw new Error("OCR text replacement changed the original overlay placement or width: "+JSON.stringify({beforeBox,afterBox}));
    if(afterInk!==sampledInk)throw new Error("OCR replacement changed the sampled source ink color: "+JSON.stringify({sampledInk,afterInk}));
    await firstOverlay.screenshot({path:"tests/e2e/artifacts/infographic-after-edit.png"});
    await page.getByRole("button",{name:"مراجعة النص"}).first().click();
    const review=page.locator("#ocrReviewText");
    await review.waitFor({state:"visible"});
    const extracted=await review.inputValue();
    const arabicChars=(extracted.match(/[\u0600-\u06ff]/g)||[]).length;
    const normalize=value=>(value||"").normalize("NFC").replace(/[\u064B-\u065F\u0670\u0640]/g,"").replace(/\s+/g,"");
    const anchors=fs.readFileSync("tests/e2e/fixtures/user-arabic-infographic-reference.txt","utf8")
      .split(/\r?\n/).filter(line=>line.startsWith("- ")).map(line=>line.slice(2).trim());
    const matchedAnchors=anchors.filter(anchor=>normalize(extracted).includes(normalize(anchor)));
    if(detectedLines<4||arabicChars<30||matchedAnchors.length<3)
      throw new Error("Infographic ROI OCR returned too little verified text: "+JSON.stringify({detectedLines,arabicChars,matchedAnchors,extracted}));
    const changed=extracted+" [ROI-EDIT-VERIFIED]";
    await review.fill(changed);
    await page.locator("#ocrReviewSave").click();
    await page.getByRole("button",{name:"مراجعة النص"}).first().click();
    const persisted=await page.locator("#ocrReviewText").inputValue();
    if(!persisted.includes("[ROI-EDIT-VERIFIED]"))throw new Error("Infographic OCR edit did not persist");
    // The review dialog is a full-screen modal (z-index 30) and correctly
    // blocks clicks on the underlying tabs. Close it explicitly before
    // switching to the file tab; otherwise Playwright reports a false UI failure.
    await page.locator("#ocrReviewCancel").click();
    await page.locator("#ocrReview").waitFor({state:"hidden"});
    await page.locator("#hybrid-tab-file").click();
    const saveButton = page.locator("#save");
    await saveButton.waitFor({ state: "visible" });
    if (await saveButton.isDisabled()) throw new Error("Save is disabled after editing the infographic OCR overlay.");
    await saveButton.click();
    try {
      await page.waitForFunction(() => {
        const modal = document.querySelector("#rdm");
        const message = document.querySelector("#toast")?.textContent || "";
        return modal?.classList.contains("on") || /تعذّر|خطأ|فشل/.test(message);
      }, null, { timeout: 20000 });
    } catch (error) {
      const diagnostic = await page.evaluate(() => ({
        saveDisabled: !!document.querySelector("#save")?.disabled,
        readyModalClass: document.querySelector("#rdm")?.className || "",
        toast: document.querySelector("#toast")?.textContent || "",
        toastDisplay: getComputedStyle(document.querySelector("#toast")).display
      }));
      throw new Error("Infographic edited PDF save did not finish: " + JSON.stringify(diagnostic));
    }
    const saveState = await page.evaluate(() => ({
      modalVisible: !!document.querySelector("#rdm")?.classList.contains("on"),
      toast: document.querySelector("#toast")?.textContent || ""
    }));
    if (!saveState.modalVisible) throw new Error("PDF save preparation failed: " + saveState.toast);
    const savedArray=await page.evaluate(async()=>{
      const link=document.querySelector("#rdd");
      if(!link?.href?.startsWith("blob:"))throw new Error("Saved infographic PDF Blob URL was not created");
      const response=await fetch(link.href);return Array.from(new Uint8Array(await response.arrayBuffer()));
    });
    const savedBytes=Buffer.from(savedArray);
    if(savedBytes.subarray(0,5).toString("ascii")!=="%PDF-")throw new Error("Infographic edited output is not a valid PDF");
    // The editor intentionally rasterizes added Arabic text into PNG overlays
    // to preserve shaping and font appearance. Such text is visual, not a PDF
    // text object, so verify the saved page against the original raster source.
    const sourceArray=await page.evaluate(()=>Array.from(docs[0].bytes));
    const visualDiff=await page.evaluate(async({sourceBase64,savedBase64,roi})=>{
      async function render(base64){
        const raw=atob(base64),data=Uint8Array.from(raw,ch=>ch.charCodeAt(0));
        const pdf=await pdfjsLib.getDocument({data:data.slice()}).promise;
        const page=await pdf.getPage(1),viewport=page.getViewport({scale:1});
        const canvas=document.createElement("canvas");canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
        await page.render({canvasContext:canvas.getContext("2d"),viewport}).promise;
        return {canvas,context:canvas.getContext("2d")};
      }
      const [source,saved]=await Promise.all([render(sourceBase64),render(savedBase64)]);
      const width=Math.min(source.canvas.width,saved.canvas.width),height=Math.min(source.canvas.height,saved.canvas.height);
      const x0=Math.max(0,Math.floor(roi.x/roi.wrapWidth*width)-3),y0=Math.max(0,Math.floor(roi.y/roi.wrapHeight*height)-3);
      const x1=Math.min(width,Math.ceil((roi.x+roi.width)/roi.wrapWidth*width)+3),y1=Math.min(height,Math.ceil((roi.y+roi.height)/roi.wrapHeight*height)+3);
      const a=source.context.getImageData(x0,y0,x1-x0,y1-y0).data,b=saved.context.getImageData(x0,y0,x1-x0,y1-y0).data;
      let changed=0,total=a.length/4;
      for(let i=0;i<a.length;i+=4){const delta=Math.abs(a[i]-b[i])+Math.abs(a[i+1]-b[i+1])+Math.abs(a[i+2]-b[i+2]);if(delta>60)changed++;}
      return {changedPixels:changed,totalPixels:total,changedRatio:total?changed/total:0,region:{x0,y0,x1,y1}};
    },{sourceBase64:Buffer.from(sourceArray).toString("base64"),savedBase64:savedBytes.toString("base64"),roi:{...beforeBox,wrapWidth:wrapSize.width,wrapHeight:wrapSize.height}});
    if(visualDiff.changedRatio<0.003)throw new Error("Saved PDF did not visually preserve the edited OCR overlay: "+JSON.stringify(visualDiff));
    const report={status:"passed",fixture:"deterministic six-card Arabic infographic generated in browser",
      detected_lines:detectedLines,extracted_chars:extracted.length,arabic_chars:arabicChars,
      review_edit_persisted:true,overlay_edit_persisted:true,saved_pdf_valid:true,saved_pdf_contains_edited_overlay_visually:true, saved_pdf_overlay_pixel_diff:visualDiff,
      overlay_bounds_before:beforeBox,overlay_bounds_after:afterBox,sampled_ink_color:sampledInk,matched_reference_anchors:matchedAnchors,extracted_text:extracted.slice(0,5000)};
    fs.writeFileSync("infographic-ocr-e2e-results.json",JSON.stringify(report,null,2));
    console.log(JSON.stringify(report,null,2));
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1});
