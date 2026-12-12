import test from "node:test";
import assert from "node:assert/strict";
import { buildParkingGeometry, insidePolygon } from "../src/three/parkingGeometry.js";

const layout=(slots,width=800,height=600)=>({image_width:width,image_height:height,slots});
const region=(slot,x,y,w,h)=>({slot,name:`P${slot}`,points:[[x,y],[x+w,y],[x+w,y+h],[x,y+h]]});
test("vertical spaces preserve depth ordering and horizontal spaces preserve width ordering",()=>{
  const vertical=buildParkingGeometry(layout([region(9,.1,.1,.18,.3),region(2,.1,.55,.18,.3)]),[]).bays;
  assert.ok(Math.abs(vertical[0].center[0]-vertical[1].center[0])<1e-9);
  assert.ok(vertical[0].center[1]<vertical[1].center[1]);
  assert.ok(Math.abs(Math.sin(vertical[0].angle))<1e-9);
  const horizontal=buildParkingGeometry(layout([region(9,.1,.1,.3,.2),region(2,.55,.1,.3,.2)]),[]).bays;
  assert.ok(horizontal[0].center[0]<horizontal[1].center[0]);
  assert.ok(Math.abs(horizontal[0].center[1]-horizontal[1].center[1])<1e-9);
  assert.ok(Math.abs(Math.cos(horizontal[0].angle))<1e-9);
});
test("angled and perspective footprints fit completely within each configured quadrilateral",()=>{
  const slots=[{slot:1,name:"Diagonal",points:[[.4,.1],[.64,.27],[.36,.8],[.12,.63]]},
    {slot:7,name:"Perspective",points:[[.7,.1],[.78,.1],[.99,.85],[.5,.85]]}];
  const geometry=buildParkingGeometry(layout(slots),[]);
  for(const bay of geometry.bays){
    assert.ok(bay.vehicleLength>0 && bay.vehicleWidth>0);
    assert.ok(bay.footprint.every(p=>insidePolygon(p,bay.points)));
  }
  assert.ok(Math.abs(Math.sin(geometry.bays[0].angle))>.1);
});
test("corner starting point and winding do not change the car's parking axis",()=>{
  const original=region(4,.2,.1,.25,.7);
  const axis=buildParkingGeometry(layout([original]),[]).bays[0].angle;
  for(const points of [[...original.points.slice(1),original.points[0]],[...original.points].reverse()]){
    const bay=buildParkingGeometry(layout([{...original,points}]),[]).bays[0];
    assert.ok(Math.abs(Math.sin(bay.angle-axis))<1e-9);
  }
});
test("image aspect ratio is respected and state is attached by stable ID, not array index",()=>{
  const square=region(8,.1,.1,.4,.4);
  const bay=buildParkingGeometry(layout([square],1200,600),[{slot:2,occupied:true,plate:"WRONG"},{slot:8,occupied:true,plate:"RIGHT",subscribed:true}]).bays[0];
  assert.equal(bay.state.plate,"RIGHT");assert.equal(bay.kind,"monthly");
  const width=Math.abs(bay.points[1][0]-bay.points[0][0]),depth=Math.abs(bay.points[2][1]-bay.points[1][1]);
  assert.ok(Math.abs(width/depth-2)<1e-9);
});
test("changed configuration rebuilds geometry and AI state can change independently",()=>{
  const initial=layout([region(1,.1,.1,.2,.6)]);
  const first=buildParkingGeometry(initial,[{slot:1,occupied:false}]);
  const busy=buildParkingGeometry(initial,[{slot:1,occupied:true,plate:null}]);
  assert.deepEqual(first.bays[0].points,busy.bays[0].points);
  assert.equal(busy.bays[0].kind,"unknown");
  const changed=buildParkingGeometry(layout([region(1,.1,.1,.6,.2),region(6,.1,.5,.6,.2)]),[{slot:6,occupied:false,blocker:"Box"}]);
  assert.equal(changed.bays.length,2);assert.equal(changed.bays[1].kind,"blocked");
  assert.notDeepEqual(changed.bays[0].points,first.bays[0].points);
});
test("single and 32-space configurations produce finite, bounded geometry",()=>{
  for(const count of [1,32]){
    const regions=Array.from({length:count},(_,i)=>region(i+1,.1,.01+i*.03,.6,.025));
    const result=buildParkingGeometry(layout(regions),[]);
    assert.equal(result.bays.length,count);
    assert.ok(result.width>0 && result.depth>0 && result.width<=24.41 && result.depth<=24.41);
    assert.ok(result.bays.every(b=>b.points.flat().every(Number.isFinite)));
  }
});
