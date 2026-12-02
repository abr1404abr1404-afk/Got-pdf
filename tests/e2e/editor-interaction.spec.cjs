const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({
      viewport:{width:390,height:844}, deviceScaleFactor:2,
      isMobile:true, hasTouch:true, acceptDownloads:true
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.goto(base,{waitUntil:"domcontentloaded"});
    await page.locator("#file").setInputFiles(path.join(process.cwd(),"tests/e2e/fixtures/real-dubai-law.pdf"));
    await page.locator(".wrap").first().waitFor({state:"visible",timeout:90000});
    const wrap=page.locator(".wrap").first();
    await page.locator("#hybrid-tab-edit").click();
    await page.locator("#txt").click();
    const wr=await wrap.boundingBox();
    await wrap.click({position:{x:Math.round(wr.width*.35),y:Math.round(wr.height-70)}});
    const overlay=page.locator(".ov").last();
    await overlay.waitFor({state:"visible"});
    const text=overlay.locator(".t");
    await text.fill("اختبار تحريك النص أسفل الصفحة");
    await text.press("End");
    await page.locator("body").click({position:{x:8,y:8},force:true}).catch(()=>{});
    await overlay.click({force:true});
    const touchBehavior=await overlay.evaluate(el=>getComputedStyle(el).touchAction);
    if(!touchBehavior.includes("pan-x")) throw new Error("Text layer blocks horizontal touch scrolling: "+touchBehavior);
    const touchDown=await overlay.evaluate(el=>{
      let prevented=false;const fn=e=>{prevented=e.defaultPrevented};
      el.addEventListener("pointerdown",fn,{once:true});
      const r=el.getBoundingClientRect();
      el.dispatchEvent(new PointerEvent("pointerdown",{bubbles:true,cancelable:true,pointerType:"touch",pointerId:91,clientX:r.left+5,clientY:r.top+5}));
      return prevented;
    });
    if(touchDown) throw new Error("Touching text body cancels native page panning");
    const toolbar=overlay.locator(".tb");
    await toolbar.waitFor({state:"visible"});
    const checkToolbar=async()=>{
      const r=await toolbar.boundingBox();
      const vp=page.viewportSize();
      if(!r) throw new Error("Text toolbar has no layout box");
      const pos=await toolbar.evaluate(el=>getComputedStyle(el).position);
      if(pos!=="fixed") throw new Error("Floating toolbar should be viewport-docked and re-anchored to its text: "+pos);
      if(r.x < -1 || r.y < -1 || r.x+r.width > vp.width+1 || r.y+r.height > vp.height+1) {
        const viewport=await page.evaluate(()=>({innerWidth,innerHeight,clientWidth:document.documentElement.clientWidth,
          visualViewport:window.visualViewport?{width:visualViewport.width,height:visualViewport.height,
            offsetLeft:visualViewport.offsetLeft,offsetTop:visualViewport.offsetTop,scale:visualViewport.scale}:null}));
        throw new Error("Floating toolbar escaped the mobile viewport: "+JSON.stringify({r,vp,viewport}));
      }
    };
    await checkToolbar();
    await page.locator("#hybrid-tab-view").click();
    for(let i=0;i<6;i++) await page.locator("#zi").click();
    await page.waitForTimeout(400);
    await page.locator(".ov").last().click({force:true});
    const zoomedToolbar=page.locator(".ov.sel .tb").first();
    await zoomedToolbar.waitFor({state:"visible"});
    const r=await zoomedToolbar.boundingBox(),vp=page.viewportSize();
    if(!r) throw new Error("Zoomed toolbar is missing");
    const move=page.locator(".ov.sel .m").first();
    await move.waitFor({state:"visible"});
    const mr=await move.boundingBox();
    const wr2=await wrap.boundingBox();
    await page.mouse.move(mr.x+mr.width/2,mr.y+mr.height/2);
    await page.mouse.down();
    await page.mouse.move(wr2.x+wr2.width-25,wr2.y+wr2.height-12,{steps:12});
    await page.mouse.up();
    const moved=await overlay.boundingBox();
    const finalWrap=await wrap.boundingBox();
    if(!moved||moved.x<finalWrap.x-1||moved.y<finalWrap.y-1||
       moved.x+moved.width>finalWrap.x+finalWrap.width+2||
       moved.y+moved.height>finalWrap.y+finalWrap.height+2)
      throw new Error("Dragged text escaped the PDF page bounds near the bottom: "+JSON.stringify({moved,finalWrap}));
    await page.locator("#hybrid-tab-view").click();
    await page.locator("#thumbs").click();
    const thumbItems=page.locator("#thumbsList .thumb-item");
    await thumbItems.first().waitFor({state:"visible"});
    const beforeThumbCount=await thumbItems.count();
    if(beforeThumbCount<2) throw new Error("Page thumbnail panel did not load multiple pages");
    const beforePageKeys=await thumbItems.evaluateAll(items=>items.map(item=>item.dataset.pageKey));
    const beforeThumbGeneration=await thumbItems.first().getAttribute("data-generation");
    await page.locator("#thumbsList .thumb-row").first().locator(".thumb-reorder button").nth(1).click();
    await page.waitForFunction(before=>Number(document.querySelector("#thumbsList .thumb-item")?.dataset.generation)>Number(before),beforeThumbGeneration);
    const afterItems=page.locator("#thumbsList .thumb-item");
    const afterThumbCount=await afterItems.count();
    const afterPageKeys=await afterItems.evaluateAll(items=>items.map(item=>item.dataset.pageKey));
    if(afterThumbCount!==beforeThumbCount) throw new Error("Reordering thumbnails changed the page count");
    if(afterPageKeys[0]!==beforePageKeys[1]||afterPageKeys[1]!==beforePageKeys[0]) {
      throw new Error("Touch page reordering did not swap the intended pages: "+JSON.stringify({beforePageKeys:beforePageKeys.slice(0,3),afterPageKeys:afterPageKeys.slice(0,3)}));
    }
    // The thumbnail drawer is a full-height overlay above the viewer dock.
    // Close it before testing dock controls; otherwise Playwright correctly
    // reports the select as obscured even though the dock itself is healthy.
    await page.locator("#thumbsClose").click();
    await page.locator("#thumbsPanel").waitFor({state:"hidden"});
    const fitMode=page.locator(".pdf-viewer-dock .dock-fit");
    await fitMode.waitFor({state:"visible"});
    await fitMode.selectOption("page");
    await page.waitForTimeout(250);
    await fitMode.selectOption("actual");
    const actualZoom=await page.evaluate(()=>window.AlfalqiViewer?.getZoomPercent());
    if(actualZoom!==100) throw new Error("Actual-size mode did not set 100%: "+actualZoom);
    await fitMode.selectOption("custom");
    const customZoom=page.locator(".pdf-viewer-dock .dock-custom");
    await customZoom.fill("140");
    await customZoom.press("Enter");
    const customValue=await page.evaluate(()=>window.AlfalqiViewer?.getZoomPercent());
    if(customValue!==140) throw new Error("Custom zoom did not apply: "+customValue);
    const dockBounds=await page.locator(".pdf-viewer-dock").boundingBox();
    const mobileViewport=page.viewportSize();
    if(!dockBounds||dockBounds.x < -1 || dockBounds.x+dockBounds.width > mobileViewport.width+1) {
      throw new Error("PDF navigation dock overflows the mobile viewport: "+JSON.stringify({dockBounds,mobileViewport}));
    }
    if(errors.length) throw new Error("Browser errors: "+errors.join(" | "));
    console.log(JSON.stringify({status:"passed",viewport:page.viewportSize(),toolbar_follows_text:true,
      native_touch_pan_preserved:true,zoom_test:"passed",bottom_drag_clamped:true,errors},null,2));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exit(1)});
