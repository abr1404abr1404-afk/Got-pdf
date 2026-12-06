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
