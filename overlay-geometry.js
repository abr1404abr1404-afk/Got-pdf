(function(root){
  "use strict";
  const EPSILON = 0.5;
  function finite(value,name){
    if(typeof value!=="number"||!Number.isFinite(value))throw new TypeError(name+" must be a finite number.");
    return value;
  }
  function normalizeAngle(value){
    finite(value,"angle");
    return ((value%360)+360)%360;
  }
  function rotatedBounds(rect,angle){
    const x=finite(rect.x,"x"),y=finite(rect.y,"y"),width=finite(rect.width,"width"),height=finite(rect.height,"height");
    if(width<=0||height<=0)throw new RangeError("Object width and height must be positive.");
    const radians=normalizeAngle(angle)*Math.PI/180,cosine=Math.abs(Math.cos(radians)),sine=Math.abs(Math.sin(radians));
    const rotatedWidth=width*cosine+height*sine,rotatedHeight=width*sine+height*cosine;
    const centerX=x+width/2,centerY=y+height/2;
    return {x0:centerX-rotatedWidth/2,y0:centerY-rotatedHeight/2,x1:centerX+rotatedWidth/2,y1:centerY+rotatedHeight/2,width:rotatedWidth,height:rotatedHeight};
  }
  function positionBounds(options){
    const anchorX=options.anchorX===undefined?0:finite(options.anchorX,"anchorX");
    if(anchorX<0||anchorX>1)throw new RangeError("anchorX must be between zero and one.");
    return rotatedBounds({x:finite(options.x,"x")-finite(options.width,"width")*anchorX,y:options.y,width:options.width,height:options.height},options.rotation||0);
  }
  function fitsAt(options){
    const pageWidth=finite(options.pageWidth,"pageWidth"),pageHeight=finite(options.pageHeight,"pageHeight");
    if(pageWidth<=0||pageHeight<=0)return false;
    const tolerance=options.tolerance===undefined?EPSILON:finite(options.tolerance,"tolerance");
    const bounds=positionBounds(options);
    return bounds.x0>=-tolerance&&bounds.y0>=-tolerance&&bounds.x1<=pageWidth+tolerance&&bounds.y1<=pageHeight+tolerance;
  }
  function fitPosition(options){
    const pageWidth=finite(options.pageWidth,"pageWidth"),pageHeight=finite(options.pageHeight,"pageHeight");
    const x=finite(options.x,"x"),y=finite(options.y,"y");
    const anchorX=options.anchorX===undefined?0:finite(options.anchorX,"anchorX");
    const bounds=positionBounds(options);
    if(bounds.width>pageWidth+EPSILON||bounds.height>pageHeight+EPSILON)return null;
    const dx=bounds.x0<0?-bounds.x0:(bounds.x1>pageWidth?pageWidth-bounds.x1:0);
    const dy=bounds.y0<0?-bounds.y0:(bounds.y1>pageHeight?pageHeight-bounds.y1:0);
    return {x:x+dx,y:y+dy};
  }
  function pdfDrawOrigin(left,bottom,width,height,cssAngle){
    left=finite(left,"left");bottom=finite(bottom,"bottom");width=finite(width,"width");height=finite(height,"height");
    if(width<=0||height<=0)throw new RangeError("Draw dimensions must be positive.");
    const cssRotation=normalizeAngle(cssAngle),pdfRotation=cssRotation===0?0:-cssRotation,radians=pdfRotation*Math.PI/180;
    const cosine=Math.cos(radians),sine=Math.sin(radians),centerX=left+width/2,centerY=bottom+height/2;
    return {x:centerX-(cosine*width/2-sine*height/2),y:centerY-(sine*width/2+cosine*height/2),rotation:pdfRotation};
  }
  function pageRotation(page){
    if(!page||typeof page!=="object")throw new TypeError("page must be an object.");
    const nativeRotation=page.nat===undefined?0:finite(page.nat,"page native rotation");
    const userRotation=page.rot===undefined?0:finite(page.rot,"page user rotation");
    const angle=normalizeAngle(nativeRotation+userRotation);
    const nearest=normalizeAngle(Math.round(angle/90)*90);
    const difference=Math.min(Math.abs(angle-nearest),360-Math.abs(angle-nearest));
    if(difference>EPSILON)throw new RangeError("Page rotation must be a multiple of 90 degrees.");
    return nearest;
  }
  function canPlaceOnPage(page){return pageRotation(page)===0;}
  function hasOverlayContent(page){
    if(!page||typeof page!=="object")return false;
    const textOrCover=Array.isArray(page.ov)&&page.ov.some(item=>item&&(
      Boolean(item.cover)||(typeof item.t==="string"&&item.t.trim().length>0)
    ));
    return textOrCover||
      (Array.isArray(page.img)&&page.img.length>0)||
      (Array.isArray(page.an)&&page.an.length>0);
  }
  function rotatedPageOverlayIndexes(pages){
    if(!Array.isArray(pages))throw new TypeError("pages must be an array.");
    const indexes=[];
    pages.forEach((page,index)=>{if(!canPlaceOnPage(page)&&hasOverlayContent(page))indexes.push(index)});
    return indexes;
  }
  function assertValidOverlayRotations(pages){
    if(!Array.isArray(pages))throw new TypeError("pages must be an array.");
    pages.forEach((page,pageIndex)=>{
      if(!page||typeof page!=="object")throw new TypeError("page "+pageIndex+" must be an object.");
      for(const [collection,label] of [[page.ov,"text overlays"],[page.img,"image overlays"]]){
        if(collection===undefined||collection===null)continue;
        if(!Array.isArray(collection))throw new TypeError(label+" on page "+pageIndex+" must be an array.");
        collection.forEach((item,itemIndex)=>{
          if(!item||typeof item!=="object")throw new TypeError(label+" item "+itemIndex+" on page "+pageIndex+" must be an object.");
          if(item.rotation!==undefined)normalizeAngle(item.rotation);
        });
      }
    });
    return true;
  }
  root.AlFaqiOverlayGeometry=Object.freeze({
    normalizeAngle,rotatedBounds,positionBounds,fitsAt,fitPosition,pdfDrawOrigin,
    pageRotation,canPlaceOnPage,hasOverlayContent,rotatedPageOverlayIndexes,assertValidOverlayRotations
  });
})(typeof window!=="undefined"?window:globalThis);