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
    const textBox=await text.boundingBox();
    if(!textBox) throw new Error("New text overlay has no visible text box");
    const tapX=textBox.x+textBox.width*.45;
    const tapY=textBox.y+textBox.height*.5;
    await page.touchscreen.tap(tapX,tapY);
    await page.touchscreen.tap(tapX,tapY);
    const tappedCaret=await page.evaluate(()=>{
      const node=document.querySelector(".ov.sel .t");
      const selection=window.getSelection();
      return {editable:node?.getAttribute("contenteditable"),offset:selection?.anchorOffset??-1,
        length:node?.textContent?.length??0,text:node?.textContent??""};
    });
    if(tappedCaret.editable!=="true"||tappedCaret.offset<=0||tappedCaret.offset>=tappedCaret.length){
      throw new Error("Tapping the middle of mobile overlay text did not place the caret at the tapped word: "+JSON.stringify(tappedCaret));
    }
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
    // Target the editable text itself: the overlay container can extend over
    // adjacent page space at high zoom, so a center click may land outside it.
    const zoomedText=page.locator(".ov").last().locator(".t");
    const zoomedTextBox=await zoomedText.boundingBox();
    if(!zoomedTextBox||zoomedTextBox.width<2||zoomedTextBox.height<2)
      throw new Error("Zoomed editable text has no usable hit area: "+JSON.stringify(zoomedTextBox));
    // Hit the rendered text glyph area rather than the top-left padding/line
    // box, which may contain no glyph after Arabic shaping and zoom scaling.
    await zoomedText.click({force:true,position:{
      x:Math.max(1,zoomedTextBox.width*.5),y:Math.max(1,zoomedTextBox.height*.5)
    }});
    const selectedOverlay=page.locator(".ov.sel").last();
    await selectedOverlay.waitFor({state:"visible"});
    const zoomedToolbar=selectedOverlay.locator(".tb");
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
    if(errors.length) throw new Error("Browser errors: "+errors.join(" | "));
    console.log(JSON.stringify({status:"passed",viewport:page.viewportSize(),toolbar_follows_text:true,
      native_touch_pan_preserved:true,zoom_test:"passed",bottom_drag_clamped:true,errors},null,2));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exit(1)});
