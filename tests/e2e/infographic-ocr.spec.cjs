const { chromium } = require("playwright");
const fs = require("node:fs");

const base = process.env.APP_URL || "http://127.0.0.1:4173";

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    page.setDefaultTimeout(180000);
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
      ctx.fillStyle="#087f72";ctx.fillRect(0,0,720,150);
      ctx.fillStyle="#ffffff";ctx.font="bold 46px Arial";ctx.textAlign="center";ctx.direction="rtl";
      ctx.fillText("تقرير الاستراتيجية التعليمية",360,92);
      const labels=["الفئة المستهدفة","آلية التنفيذ","الأثر التعليمي","الشواهد التنفيذية","خطة التواصل","قياس النتائج"];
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
    await page.getByRole("button",{name:"مراجعة النص"}).first().click();
    const review=page.locator("#ocrReviewText");
    await review.waitFor({state:"visible"});
    const extracted=await review.inputValue();
    const arabicChars=(extracted.match(/[\u0600-\u06ff]/g)||[]).length;
    if(detectedLines<4||arabicChars<30)
      throw new Error("Infographic ROI OCR returned too little text: "+JSON.stringify({detectedLines,arabicChars,extracted}));
    const changed=extracted+" [ROI-EDIT-VERIFIED]";
    await review.fill(changed);
    await page.locator("#ocrReviewSave").click();
    await page.getByRole("button",{name:"مراجعة النص"}).first().click();
    const persisted=await page.locator("#ocrReviewText").inputValue();
    if(!persisted.includes("[ROI-EDIT-VERIFIED]"))throw new Error("Infographic OCR edit did not persist");
    const report={status:"passed",fixture:"deterministic six-card Arabic infographic generated in browser",
      detected_lines:detectedLines,extracted_chars:extracted.length,arabic_chars:arabicChars,
      review_edit_persisted:true,extracted_text:extracted.slice(0,5000)};
    fs.writeFileSync("infographic-ocr-e2e-results.json",JSON.stringify(report,null,2));
    console.log(JSON.stringify(report,null,2));
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1});
