/* Same-origin, integrity-checked browser OCR runtime. */
(function(){
  "use strict";
  const PREFIX="alfalqi-ocr-assets-";
  const ROOT=new URL("./",document.baseURI);
  const MANIFEST_URL=new URL("static/runtime-manifest.json",ROOT);
  let installPromise=null;
  const hex=bytes=>Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");
  async function sha256(bytes){
    if(!crypto.subtle)throw new Error("يتطلب التحقق من ملفات OCR متصفحًا آمنًا يدعم Web Crypto.");
    return hex(await crypto.subtle.digest("SHA-256",bytes));
  }
  function assetUrl(path){
    if(typeof path!=="string"||!path.startsWith("vendor/ocr/")||path.split("/").includes("..")||path.startsWith("/")){
      throw new Error("مسار ملف OCR غير صالح.");
    }
    return new URL("static/"+path,ROOT);
  }
  async function readManifest(){
    const manifestCache=await caches.open("alfalqi-ocr-manifest-v1");
    let response;
    try{
      response=await fetch(MANIFEST_URL,{cache:"no-store",credentials:"same-origin"});
      if(!response.ok||(response.url&&new URL(response.url).origin!==location.origin))throw new Error("manifest fetch failed");
      await manifestCache.put(MANIFEST_URL.href,response.clone());
    }catch(error){
      response=await manifestCache.match(MANIFEST_URL.href);
      if(!response)throw new Error("تعذّر تحميل قائمة ملفات OCR المحلية؛ اتصل بالإنترنت لإعداد OCR أول مرة.");
    }
    const manifest=await response.json();
    if(manifest.schemaVersion!==1||manifest.runtime!=="browser-ocr"||!Array.isArray(manifest.assets)||manifest.assets.length<8){
      throw new Error("قائمة ملفات OCR المحلية غير مكتملة أو غير مدعومة.");
    }
    for(const item of manifest.assets){
      if(!Number.isSafeInteger(item.bytes)||item.bytes<=0||!/^[a-f0-9]{64}$/.test(item.sha256||""))throw new Error("بيانات التحقق غير صالحة لأحد ملفات OCR.");
      assetUrl(item.path);
    }
    const digest=await sha256(new TextEncoder().encode(JSON.stringify(manifest)));
    return {manifest,cacheName:PREFIX+digest.slice(0,24)};
  }
  async function cacheIsValid(cache,assets,onProgress){
    for(let i=0;i<assets.length;i++){
      const item=assets[i],url=assetUrl(item.path),response=await cache.match(url.href);
      if(!response)return false;
      const bytes=await response.arrayBuffer();
      if(bytes.byteLength!==item.bytes||await sha256(bytes)!==item.sha256)return false;
      if(onProgress)onProgress({status:"تحقق من الملفات المحفوظة",progress:(i+1)/assets.length});
    }
    return true;
  }
  async function install(onProgress){
    if(!("caches" in window))throw new Error("التخزين المحلي للملفات غير متاح في هذا المتصفح.");
    const {manifest,cacheName}=await readManifest();
    const current=await caches.open(cacheName);
    if(await cacheIsValid(current,manifest.assets,onProgress))return {ready:true,assets:manifest.assets.length};
    const stageName=cacheName+"-staging";
    await caches.delete(stageName);
    const stage=await caches.open(stageName);
    try{
      for(let i=0;i<manifest.assets.length;i++){
        const item=manifest.assets[i],url=assetUrl(item.path);
        const response=await fetch(url,{cache:"no-store",credentials:"same-origin"});
        if(!response.ok||new URL(response.url).origin!==location.origin)throw new Error("تعذّر تنزيل ملف OCR محلي: "+item.path);
        const bytes=await response.arrayBuffer();
        if(bytes.byteLength!==item.bytes||await sha256(bytes)!==item.sha256)throw new Error("فشل التحقق من سلامة ملف OCR: "+item.path);
        const headers=new Headers(response.headers);
        headers.set("X-Got-Pdf-OCR-SHA256",item.sha256);
        await stage.put(url.href,new Response(bytes,{status:200,headers}));
        if(onProgress)onProgress({status:"تنزيل ملفات OCR المحلية",progress:(i+1)/manifest.assets.length});
      }
      for(const request of await stage.keys()){
        const response=await stage.match(request);
        if(!response)throw new Error("تعذّر تفعيل ملفات OCR بعد تنزيلها.");
        await current.put(request,response);
      }
      if(!await cacheIsValid(current,manifest.assets,onProgress))throw new Error("فشل التحقق النهائي من ملفات OCR المحلية.");
      await caches.delete(stageName);
      for(const name of await caches.keys()){
        if(name.startsWith(PREFIX)&&name!==cacheName)await caches.delete(name);
      }
      return {ready:true,assets:manifest.assets.length};
    }catch(error){
      await caches.delete(stageName);
      throw error;
    }
  }
  function ensureInstalled(onProgress){
    if(!installPromise)installPromise=install(onProgress).catch(error=>{installPromise=null;throw error;});
    return installPromise;
  }
  function workerOptions(){
    const root=new URL("static/vendor/ocr/",ROOT).href;
    return {
      workerPath:new URL("worker.min.js",root).href,
      corePath:new URL("core/",root).href,
      langPath:new URL("lang/",root).href,
      cacheMethod:"none"
    };
  }
  window.GotPdfOcrRuntime={ensureInstalled,workerOptions};
})();