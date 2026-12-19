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
    // The newly inserted overlay can sit below the mobile visual viewport
    // even while it remains inside the layout viewport. Bring its glyphs into
    // the actual touchable viewport before deriving screen-relative tap data.
    await text.scrollIntoViewIfNeeded();
    await page.waitForTimeout(100);
    const textBox=await text.boundingBox();
    if(!textBox) throw new Error("New text overlay has no visible text box");
    const tapPoint=await text.evaluate(el=>{
      const range=document.createRange();
      range.selectNodeContents(el);
      const textRects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
      const box=el.closest(".ov").getBoundingClientRect();
      for(const r of textRects){
        const left=Math.max(r.left,box.left),right=Math.min(r.right,box.right);
        const top=Math.max(r.top,box.top),bottom=Math.min(r.bottom,box.bottom);
        if(right<=left||bottom<=top)continue;
        for(const fx of [.5,.25,.75]){
          for(const fy of [.5,.35,.65]){
            const x=left+(right-left)*fx,y=top+(bottom-top)*fy;
            const hit=document.elementFromPoint(x,y);
            if(hit&&hit.closest(".ov")===el.closest(".ov")&&hit.closest(".t")===el)
              return {x,y,hit:hit.tagName,hitClass:String(hit.className||""),textRect:{left,top,right,bottom},overlayRect:{left:box.left,top:box.top,right:box.right,bottom:box.bottom}};
          }
        }
      }
      return null;
    });
    if(!tapPoint)throw new Error("No tappable point exists inside the visible Arabic text glyphs");
    // Capture the real touch/focus/selection sequence without changing it.
    await page.evaluate(() => {
      window.__tapTrace = [];
      for (const type of ["pointerdown","pointerup","click","focusin","focusout","selectionchange"]) {
        document.addEventListener(type, event => {
          const overlay = document.querySelector(".ov");
          const active = document.activeElement;
          const selection = window.getSelection();
          window.__tapTrace.push({
            type, pointerType:event.pointerType||null, clientX:event.clientX??null, clientY:event.clientY??null, pageX:event.pageX??null, pageY:event.pageY??null, screenX:event.screenX??null, screenY:event.screenY??null, target:event.target?.className||event.target?.tagName||null,
            selected:!!overlay?.classList.contains("sel"), editing:!!overlay?.classList.contains("edit"),
            contentEditable:overlay?.querySelector(".t")?.getAttribute("contenteditable"),
            active:active?.className||active?.tagName||null,
            anchorInside:!!selection?.anchorNode&&!!overlay?.querySelector(".t")?.contains(selection.anchorNode),
            anchorOffset:selection?.anchorOffset??-1
          });
        }, true);
      }
    });
    const preTap=await page.evaluate(({x,y})=>{const el=document.elementFromPoint(x,y);return {x,y,tag:el?.tagName??null,className:String(el?.className||""),html:el?.outerHTML?.slice(0,180)??null,viewport:{width:innerWidth,height:innerHeight,clientWidth:document.documentElement.clientWidth,clientHeight:document.documentElement.clientHeight,scrollX,scrollY,visualViewport:window.visualViewport?{width:visualViewport.width,height:visualViewport.height,offsetLeft:visualViewport.offsetLeft,offsetTop:visualViewport.offsetTop,pageLeft:visualViewport.pageLeft,pageTop:visualViewport.pageTop,scale:visualViewport.scale}:null}}},tapPoint);
    // Playwright's emulated touch coordinates are screen-relative, while
    // getClientRects()/elementFromPoint use client coordinates. Account for
    // the emulated screen origin as well as any visual-viewport offset.
    const touchPoint=await page.evaluate(({x,y})=>({
      x:x+(window.screenX||0)-(window.visualViewport?.offsetLeft||0),
      y:y+(window.screenY||0)-(window.visualViewport?.offsetTop||0)
    }),tapPoint);
    await page.touchscreen.tap(touchPoint.x,touchPoint.y);
    // Selecting the overlay can re-dock its floating toolbar and shift the
    // emulated visual viewport. Re-measure the same visible glyph before the
    // second tap so the double-tap lands on the text rather than stale page
    // coordinates.
    const secondTouchPoint=await text.evaluate(el=>{
      const range=document.createRange();
      range.selectNodeContents(el);
      const overlay=el.closest(".ov").getBoundingClientRect();
      const rects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
      for(const r of rects){
        const left=Math.max(r.left,overlay.left),right=Math.min(r.right,overlay.right);
        const top=Math.max(r.top,overlay.top),bottom=Math.min(r.bottom,overlay.bottom);
        if(right<=left||bottom<=top)continue;
        const x=(left+right)/2,y=(top+bottom)/2,hit=document.elementFromPoint(x,y);
        if(hit&&hit.closest(".ov")===el.closest(".ov")&&hit.closest(".t")===el)
          return {x:x+(window.screenX||0)-(window.visualViewport?.offsetLeft||0),
            y:y+(window.screenY||0)-(window.visualViewport?.offsetTop||0)};
      }
      return null;
    });
    if(!secondTouchPoint)throw new Error("Could not re-measure the visible text after selecting its overlay");
    await page.touchscreen.tap(secondTouchPoint.x,secondTouchPoint.y);
    const tappedCaret=await page.evaluate(()=>{
      const node=document.querySelector(".ov.sel .t");
      const selection=window.getSelection(),anchor=selection?.anchorNode;
      let textOffset=-1;
      if(node&&anchor&&node.contains(anchor)){
        const range=document.createRange();range.selectNodeContents(node);
        try{range.setEnd(anchor,selection.anchorOffset);textOffset=range.toString().length}catch(e){}
      }
      return {editable:node?.getAttribute("contenteditable"),offset:selection?.anchorOffset??-1,
        textOffset,anchorType:anchor?.nodeType??null,anchorName:anchor?.nodeName??null,
        anchorText:anchor?.textContent?.slice(0,80)??null,focusOffset:selection?.focusOffset??-1,
        activeElement:document.activeElement?.className??document.activeElement?.tagName??null,
        collapsed:selection?.isCollapsed??null,selected:!!node?.closest(".ov")?.classList.contains("sel"),
        length:node?.textContent?.length??0,text:node?.textContent??""};
    });
    if(tappedCaret.editable!=="true"||tappedCaret.textOffset<=0||tappedCaret.textOffset>=tappedCaret.length){
      const tapTrace=await page.evaluate(()=>window.__tapTrace||[]);
      throw new Error("Tapping the middle of mobile overlay text did not place the caret at the tapped word: "+JSON.stringify({tappedCaret,tapPoint,preTap,tapTrace}));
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
    // A high zoom level can move the edited text beyond both viewport edges.
    // Bring the actual editable text into view before deriving its glyph hit area.
    await zoomedText.scrollIntoViewIfNeeded();
    await page.waitForTimeout(100);
    const zoomedTextBox=await zoomedText.boundingBox();
    const glyphHit=await zoomedText.evaluate(el=>{
      const range=document.createRange();
      range.selectNodeContents(el);
      const rects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
      const box=el.closest(".ov").getBoundingClientRect();
      const textBox=el.getBoundingClientRect();
      for(const r of rects){
        const left=Math.max(r.left,box.left),right=Math.min(r.right,box.right);
        const top=Math.max(r.top,box.top),bottom=Math.min(r.bottom,box.bottom);
        if(right<=left||bottom<=top)continue;
        for(const fx of [.5,.25,.75])for(const fy of [.5,.35,.65]){
          const x=left+(right-left)*fx,y=top+(bottom-top)*fy,hit=document.elementFromPoint(x,y);
          if(hit&&hit.closest(".ov")===el.closest(".ov")&&hit.closest(".t")===el)
            return {x,y,localX:x-textBox.left,localY:y-textBox.top,rect:{left,top,right,bottom},hit:hit.tagName};
        }
      }
      return null;
    });
    if(!zoomedTextBox||zoomedTextBox.width<2||zoomedTextBox.height<2||!glyphHit)
      throw new Error("Zoomed Arabic text has no actual hit-testable glyph point: "+JSON.stringify({zoomedTextBox,glyphHit}));
    // Range hit-testing and Playwright's box can differ by the current
    // document scroll offset in the mobile zoom emulation. Preserve the
    // glyph's position within the text node, then anchor it to Playwright's
    // measured text box for the actual click.
    await page.mouse.click(
      zoomedTextBox.x+glyphHit.localX,
      zoomedTextBox.y+glyphHit.localY
    );
    const selectedOverlay=page.locator(".ov.sel").last();
    await selectedOverlay.waitFor({state:"visible",timeout:5000}).catch(async()=>{
      const state=await page.evaluate(()=>({
        overlays:[...document.querySelectorAll(".ov")].map(el=>({className:el.className,
          text:el.querySelector(".t")?.textContent,rect:(()=>{const r=el.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height}})()})),
        active:document.activeElement?.outerHTML?.slice(0,240),
        hit:(()=>{const e=document.elementFromPoint(0,0);return e?.outerHTML?.slice(0,120)})()
      }));
      throw new Error("Zoomed text tap did not select its overlay: "+JSON.stringify({zoomedTextBox,glyphHit,state}));
    });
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
