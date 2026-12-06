import test from "node:test";
import assert from "node:assert/strict";
import "../../overlay-geometry.js";

const geometry=globalThis.AlFaqiOverlayGeometry;
assert.ok(geometry,"AlFaqiOverlayGeometry must be exported");

test("normalizes positive and negative angles",()=>{
  assert.equal(geometry.normalizeAngle(0),0);
  assert.equal(geometry.normalizeAngle(375),15);
  assert.equal(geometry.normalizeAngle(-15),345);
  assert.equal(geometry.normalizeAngle(720),0);
});

test("rejects non-finite and non-number rotation values",()=>{
  for(const value of [NaN,Infinity,-Infinity,"15",true,null])assert.throws(()=>geometry.normalizeAngle(value),TypeError);
});

test("computes the rotated extent around the object's centre",()=>{
  const bounds=geometry.rotatedBounds({x:10,y:20,width:80,height:20},90);
  assert.ok(Math.abs(bounds.x0-40)<1e-8);
  assert.ok(Math.abs(bounds.x1-60)<1e-8);
  assert.ok(Math.abs(bounds.y0-(-10))<1e-8);
  assert.ok(Math.abs(bounds.y1-70)<1e-8);
  assert.ok(Math.abs(bounds.width-20)<1e-8);
  assert.ok(Math.abs(bounds.height-80)<1e-8);
});

test("checks anchored text bounds against the rendered page rectangle",()=>{
  const valid={x:300,y:200,width:100,height:40,anchorX:0.5,rotation:90,pageWidth:600,pageHeight:800};
  assert.equal(geometry.fitsAt(valid),true);
  assert.equal(geometry.fitsAt({...valid,x:5}),false);
});

test("clamps rotated movement to the visible page bounds",()=>{
  const moved=geometry.fitPosition({x:590,y:780,width:40,height:20,rotation:45,pageWidth:600,pageHeight:800});
  assert.ok(moved);
  assert.ok(geometry.fitsAt({...moved,width:40,height:20,rotation:45,pageWidth:600,pageHeight:800}));
  assert.ok(moved.x<590&&moved.y<780);
});

test("rejects an object whose rotated extent cannot fit the page",()=>{
  const moved=geometry.fitPosition({x:50,y:50,width:200,height:20,rotation:45,pageWidth:100,pageHeight:100});
  assert.equal(moved,null);
});

test("PDF draw origin preserves centre and reverses CSS clockwise rotation",()=>{
  const placement=geometry.pdfDrawOrigin(10,20,80,20,90);
  assert.ok(Math.abs((placement.x+Math.cos(placement.rotation*Math.PI/180)*40-Math.sin(placement.rotation*Math.PI/180)*10)-50)<1e-8);
  assert.ok(Math.abs((placement.y+Math.sin(placement.rotation*Math.PI/180)*40+Math.cos(placement.rotation*Math.PI/180)*10)-30)<1e-8);
  assert.equal(placement.rotation,-90);
});

test("zero-angle placement does not move the image",()=>{
  assert.deepEqual(geometry.pdfDrawOrigin(12,34,56,78,0),{x:12,y:34,rotation:0});
});

test("normalizes native and editor page rotations before checking placement",()=>{
  assert.equal(geometry.pageRotation({nat:0,rot:0}),0);
  assert.equal(geometry.pageRotation({nat:90,rot:270}),0);
  assert.equal(geometry.pageRotation({nat:270,rot:0}),270);
  assert.equal(geometry.canPlaceOnPage({nat:90,rot:270}),true);
  assert.equal(geometry.canPlaceOnPage({nat:90,rot:0}),false);
  assert.equal(geometry.canPlaceOnPage({nat:0,rot:90}),false);
});

test("rejects invalid non-quarter-turn page rotation",()=>{
  assert.throws(()=>geometry.pageRotation({nat:45,rot:0}),RangeError);
  assert.throws(()=>geometry.pageRotation({nat:NaN,rot:0}),TypeError);
  assert.throws(()=>geometry.pageRotation(null),TypeError);
});

test("finds rotated pages with placed content before PDF export",()=>{
  const pages=[
    {nat:90,rot:0,ov:[],img:[],an:[]},
    {nat:90,rot:0,ov:[{t:"ملاحظة"}],img:[],an:[]},
    {nat:0,rot:0,ov:[],img:[{x:.2,y:.2}],an:[]},
    {nat:0,rot:270,ov:[],img:[],an:[{t:"hl"}]},
    {nat:0,rot:90,ov:[{t:"   "}],img:[],an:[]}
  ];
  assert.equal(geometry.hasOverlayContent(pages[0]),false);
  assert.deepEqual(geometry.rotatedPageOverlayIndexes(pages),[1,3]);
});

test("treats cleanup covers as placed content even without replacement text",()=>{
  assert.equal(geometry.hasOverlayContent({nat:90,rot:0,ov:[{t:"",cover:{x:0,y:0,w:1,h:1}}]}),true);
  assert.throws(()=>geometry.rotatedPageOverlayIndexes({}),TypeError);
});

test("keeps the object centre fixed at all quarter-turn rotations",()=>{
  const rect={x:17,y:29,width:83,height:31};
  const cx=rect.x+rect.width/2,cy=rect.y+rect.height/2;
  for(const angle of [0,90,180,270,360,-90]){
    const bounds=geometry.rotatedBounds(rect,angle);
    assert.ok(Math.abs((bounds.x0+bounds.x1)/2-cx)<1e-8, "centre x at "+angle);
    assert.ok(Math.abs((bounds.y0+bounds.y1)/2-cy)<1e-8, "centre y at "+angle);
    const expectedSwap=Math.abs(geometry.normalizeAngle(angle))%180===90;
    assert.ok(Math.abs(bounds.width-(expectedSwap?rect.height:rect.width))<1e-7);
    assert.ok(Math.abs(bounds.height-(expectedSwap?rect.width:rect.height))<1e-7);
  }
});

test("PDF export placement preserves the centre for each quarter turn",()=>{
  const left=17,bottom=29,width=83,height=31;
  for(const angle of [0,90,180,270]){
    const placement=geometry.pdfDrawOrigin(left,bottom,width,height,angle);
    const radians=placement.rotation*Math.PI/180;
    const cx=placement.x+Math.cos(radians)*width/2-Math.sin(radians)*height/2;
    const cy=placement.y+Math.sin(radians)*width/2+Math.cos(radians)*height/2;
    assert.ok(Math.abs(cx-(left+width/2))<1e-7, "centre x at "+angle);
    assert.ok(Math.abs(cy-(bottom+height/2))<1e-7, "centre y at "+angle);
    assert.equal(placement.rotation,angle===0?0:-angle);
  }
});

test("keeps page placement blocked for every non-zero native quarter turn",()=>{
  for(const angle of [90,180,270]){
    assert.equal(geometry.canPlaceOnPage({nat:angle,rot:0}),false);
    assert.deepEqual(geometry.rotatedPageOverlayIndexes([{nat:angle,rot:0,ov:[{t:"note"}]}]),[0]);
    assert.deepEqual(geometry.rotatedPageOverlayIndexes([{nat:angle,rot:0,ov:[]}]),[]);
  }
});
 
test("preflights overlay rotations before PDF export",()=>{
  assert.equal(geometry.assertValidOverlayRotations([
    {ov:[{t:"Arabic",rotation:15},{t:""}],img:[{rotation:270}]},
    {ov:[],img:[]}
  ]),true);
  for(const rotation of [NaN,Infinity,-Infinity,"15",true,null]){
    assert.throws(()=>geometry.assertValidOverlayRotations([{ov:[{t:"note",rotation}],img:[]}]),TypeError);
    assert.throws(()=>geometry.assertValidOverlayRotations([{ov:[],img:[{rotation}]}]),TypeError);
  }
  assert.throws(()=>geometry.assertValidOverlayRotations([{ov:{},img:[]}]),TypeError);
  assert.throws(()=>geometry.assertValidOverlayRotations([null]),TypeError);
});
