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
  root.AlFaqiOverlayGeometry=Object.freeze({normalizeAngle,rotatedBounds,positionBounds,fitsAt,fitPosition,pdfDrawOrigin});
})(typeof window!=="undefined"?window:globalThis);