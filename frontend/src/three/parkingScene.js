import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { buildParkingGeometry } from "./parkingGeometry.js";

const COLORS={free:0x24bd9a,parked:0x2ec786,stop:0xf3b44c,monthly:0xab8df1,blocked:0xf17d79,unknown:0x93a7bb};
const CAR_COLORS=[0xdce9f2,0x438ee0,0xe5bd58,0x45b8a2,0xd17971,0x8c88db];

function disposeTree(tree) {
  const geometries=new Set(),materials=new Set(),textures=new Set();
  tree.traverse(object=>{
    if(object.geometry) geometries.add(object.geometry);
    for(const material of Array.isArray(object.material)?object.material:[object.material]) {
      if(!material) continue;
      materials.add(material);
      for(const value of Object.values(material)) if(value?.isTexture) textures.add(value);
    }
  });
  textures.forEach(t=>t.dispose()); materials.forEach(m=>m.dispose()); geometries.forEach(g=>g.dispose());
}

function label(text,color=0xffffff,width=3,height=.7) {
  const canvas=document.createElement("canvas"); canvas.width=512; canvas.height=112;
  const ctx=canvas.getContext("2d");
  ctx.fillStyle="#102638ed"; ctx.beginPath(); ctx.roundRect(3,3,506,106,18);ctx.fill();
  ctx.strokeStyle=`#${color.toString(16).padStart(6,"0")}`;ctx.lineWidth=5;ctx.stroke();
  ctx.fillStyle="#ffffff";ctx.textAlign="center";ctx.textBaseline="middle";
  let font=48;
  do {ctx.font=`600 ${font--}px system-ui`;} while(ctx.measureText(text).width>468 && font>12);
  ctx.fillText(text,256,57);
  const texture=new THREE.CanvasTexture(canvas); texture.colorSpace=THREE.SRGBColorSpace;
  const sprite=new THREE.Sprite(new THREE.SpriteMaterial({map:texture,depthTest:true}));
  sprite.scale.set(width,height,1);
  return sprite;
}

function makeCar(bay) {
  const car=new THREE.Group();
  const body=new THREE.MeshStandardMaterial({color:CAR_COLORS[(bay.slot-1)%CAR_COLORS.length],metalness:.4,roughness:.32});
  const glass=new THREE.MeshStandardMaterial({color:0x18324a,metalness:.55,roughness:.19});
  const rubber=new THREE.MeshStandardMaterial({color:0x101c2b,roughness:.9});
  const rim=new THREE.MeshStandardMaterial({color:0x8999aa,metalness:.7,roughness:.3});
  function box(w,h,l,x,y,z,material,radius=.04) {
    const mesh=new THREE.Mesh(new RoundedBoxGeometry(w,h,l,2,radius),material);
    mesh.position.set(x,y,z);mesh.castShadow=true; car.add(mesh);return mesh;
  }
  box(.86,.29,1.86,0,.35,0,body,.11);
  box(.69,.3,.94,0,.6,-.03,glass,.08);
  box(.63,.07,.66,0,.77,-.1,body,.05);
  box(.8,.08,.48,0,.49,.63,body,.04);
  const headlight=new THREE.MeshStandardMaterial({color:0xfff2c2,emissive:0xffdc82,emissiveIntensity:.4});
  const tail=new THREE.MeshStandardMaterial({color:0xc54b45});
  for(const x of [-.29,.29]) {
    box(.18,.08,.035,x,.37,.936,headlight,.01);
    box(.18,.07,.035,x,.37,-.936,tail,.01);
  }
  for(const x of [-.44,.44]) for(const z of [-.59,.59]) {
    const wheel=new THREE.Mesh(new THREE.CylinderGeometry(.17,.17,.12,16),rubber);
    wheel.rotation.z=Math.PI/2;wheel.position.set(x,.2,z);wheel.castShadow=true;car.add(wheel);
    const hub=new THREE.Mesh(new THREE.CylinderGeometry(.09,.09,.125,12),rim);
    hub.rotation.z=Math.PI/2;hub.position.copy(wheel.position);car.add(hub);
  }
  const plate=label(bay.state.plate || "UNREADABLE",0xd7e2ed,.56,.12);
  // Plate remains readable from any orbit angle; the selected detail shows full text.
  plate.position.set(0,.36,.97);car.add(plate);
  car.scale.set(bay.vehicleWidth,bay.vehicleWidth,bay.vehicleLength/2);
  car.rotation.y=bay.angle;
  car.position.set(bay.center[0],.1,bay.center[1]);
  car.userData.slotId=bay.slot;
  return car;
}

function makeBlocker(bay) {
  const group=new THREE.Group();
  const yellow=new THREE.MeshStandardMaterial({color:0xf5bb43,roughness:.7});
  const dark=new THREE.MeshStandardMaterial({color:0x27323e});
  for(const x of [-.34,.34]) {
    const post=new THREE.Mesh(new THREE.BoxGeometry(.1,.58,.12),dark);post.position.set(x,.36,0);group.add(post);
    const base=new THREE.Mesh(new THREE.BoxGeometry(.3,.08,.4),dark);base.position.set(x,.11,0);group.add(base);
  }
  const bar=new THREE.Mesh(new THREE.BoxGeometry(.96,.25,.13),yellow);bar.position.y=.57;group.add(bar);
  for(let x=-.3;x<=.31;x+=.2) {
    const stripe=new THREE.Mesh(new THREE.BoxGeometry(.09,.25,.14),dark);stripe.position.set(x,.57,0);stripe.rotation.z=-.38;group.add(stripe);
  }
  group.scale.setScalar(Math.min(bay.vehicleWidth,bay.vehicleLength*.8));
  group.rotation.y=bay.angle;group.position.set(bay.center[0],.1,bay.center[1]);
  group.traverse(o=>{if(o.isMesh)o.castShadow=true;});
  return group;
}

export function createParkingScene(container,onSelect,onFailure) {
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:false,powerPreference:"low-power"});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1,1.7));
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.35;
  renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;
  renderer.domElement.setAttribute("aria-label","Interactive 3D parking scene");
  renderer.domElement.setAttribute("role","img");
  container.appendChild(renderer.domElement);
  const scene=new THREE.Scene();scene.background=new THREE.Color(0xe5edf4);
  const camera=new THREE.PerspectiveCamera(40,1,.1,240);
  const controls=new OrbitControls(camera,renderer.domElement);
  controls.enableDamping=true;controls.dampingFactor=.1;
  controls.maxPolarAngle=Math.PI/2-.04;controls.minPolarAngle=.001;
  controls.minDistance=3;controls.maxDistance=100;controls.enablePan=true;
  scene.add(new THREE.HemisphereLight(0xe5f4ff,0x51616b,2.6));
  const sun=new THREE.DirectionalLight(0xffffff,3.1);sun.position.set(-12,24,15);sun.castShadow=true;
  sun.shadow.mapSize.set(1024,1024);sun.shadow.camera.left=-22;sun.shadow.camera.right=22;
  sun.shadow.camera.top=22;sun.shadow.camera.bottom=-22;sun.shadow.normalBias=.025;scene.add(sun);
  let model=null,geometry=null,frame=0,disposed=false,layoutKey=null;
  let activeView="perspective",pointerStart=null;
  function invalidate(){if(!disposed && !frame)frame=requestAnimationFrame(draw);}
  function draw(){frame=0;if(disposed)return;controls.update();renderer.render(scene,camera);}
  controls.addEventListener("change",invalidate);
  function setView(view=activeView) {
    activeView=view;
    if(!geometry)return;
    const aspect=Math.max(.2,camera.aspect);
    // Fit the whole floor, including its extruded border and floating labels.
    const radius=Math.hypot(geometry.width,geometry.depth)/2+2;
    const verticalFov=THREE.MathUtils.degToRad(camera.fov);
    const horizontalFov=2*Math.atan(Math.tan(verticalFov/2)*aspect);
    const distance=radius/Math.sin(Math.min(verticalFov,horizontalFov)/2)*1.04;
    controls.target.set(0,0,0);camera.up.set(0,1,0);
    const direction=view==="top" ? new THREE.Vector3(0,1,.001) : new THREE.Vector3(.6,1.25,1.05).normalize();
    camera.position.copy(direction.multiplyScalar(distance));
    controls.maxDistance=Math.max(100,distance*2);camera.far=Math.max(240,distance*4);camera.updateProjectionMatrix();
    controls.update();invalidate();
  }
  const resize=()=>{
    if(disposed)return;
    const width=Math.max(1,container.clientWidth),height=Math.max(1,container.clientHeight);
    const previous=camera.aspect;camera.aspect=width/height;camera.updateProjectionMatrix();
    renderer.setSize(width,height,false);
    if(Math.abs(previous-camera.aspect)>.01)setView();else invalidate();
  };
  const observer=new ResizeObserver(resize);observer.observe(container);
  const raycaster=new THREE.Raycaster(),pointer=new THREE.Vector2();
  function pointerDown(e){if(e.button===0 || e.pointerType==="touch")pointerStart={x:e.clientX,y:e.clientY};}
  function pointerUp(e){
    if(!pointerStart || Math.hypot(e.clientX-pointerStart.x,e.clientY-pointerStart.y)>6){pointerStart=null;return;}
    pointerStart=null;if(!model)return;
    const rect=renderer.domElement.getBoundingClientRect();
    pointer.set((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1);
    raycaster.setFromCamera(pointer,camera);
    for(const hit of raycaster.intersectObject(model,true)){
      let object=hit.object;
      while(object && object.userData.slotId==null)object=object.parent;
      if(object?.userData.slotId!=null){onSelect(object.userData.slotId);break;}
    }
  }
  function contextLost(event){event.preventDefault();onFailure("3D graphics became unavailable. The parking map is shown below.");}
  renderer.domElement.addEventListener("pointerdown",pointerDown);
  renderer.domElement.addEventListener("pointerup",pointerUp);
  renderer.domElement.addEventListener("pointercancel",()=>{pointerStart=null;});
  renderer.domElement.addEventListener("webglcontextlost",contextLost);

  function update(layout,slots,selectedId) {
    geometry=buildParkingGeometry(layout,slots);
    if(model){scene.remove(model);disposeTree(model);}
    model=new THREE.Group();
    const floor=new THREE.Mesh(new THREE.BoxGeometry(geometry.width,.34,geometry.depth),new THREE.MeshStandardMaterial({color:0x233b4c,roughness:.95}));
    floor.position.y=-.17;floor.receiveShadow=true;model.add(floor);
    const base=new THREE.Mesh(new THREE.BoxGeometry(geometry.width+.12,.12,geometry.depth+.12),new THREE.MeshStandardMaterial({color:0x5e7588,metalness:.25,roughness:.7}));
    base.position.y=-.4;model.add(base);
    const grid=new THREE.GridHelper(Math.max(geometry.width,geometry.depth),24,0x4b6374,0x304c5e);
    grid.scale.set(geometry.width/Math.max(geometry.width,geometry.depth),1,geometry.depth/Math.max(geometry.width,geometry.depth));
    grid.position.y=.006;model.add(grid);
    for(const bay of geometry.bays) {
      const group=new THREE.Group();group.userData.slotId=bay.slot;
      const color=COLORS[bay.kind];
      const shape=new THREE.Shape(bay.points.map(([x,z])=>new THREE.Vector2(x,-z)));
      const material=new THREE.MeshStandardMaterial({color,roughness:.85,metalness:.1,emissive:color,emissiveIntensity:bay.slot===selectedId? .18 : .035});
      const tile=new THREE.Mesh(new THREE.ExtrudeGeometry(shape,{depth:.055,bevelEnabled:false}),material);
      const layer=(bay.state.render_layer || 0)*.004;
      tile.rotation.x=-Math.PI/2;tile.position.y=.018+layer;tile.receiveShadow=true;group.add(tile);
      const outline=new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(bay.points.map(([x,z])=>new THREE.Vector3(x,.09+layer,z))),new THREE.LineBasicMaterial({color:bay.slot===selectedId?0xffffff:0xb5d5db}));
      group.add(outline);
      const size=Math.min(bay.vehicleWidth*.92,bay.vehicleLength*.55);
      const sign=label(bay.name,color,Math.max(.5,size*1.25),Math.max(.14,size*.3));
      sign.position.set(bay.center[0],bay.state.occupied?bay.vehicleWidth*1.02+.2:.28,bay.center[1]);group.add(sign);
      if(bay.state.occupied)group.add(makeCar(bay));
      else if(bay.state.blocker)group.add(makeBlocker(bay));
      model.add(group);
    }
    scene.add(model);
    const nextKey=JSON.stringify({version:layout.version,points:layout.slots.map(r=>r.points),width:layout.image_width,height:layout.image_height});
    if(layoutKey!==nextKey){layoutKey=nextKey;setView();}
    invalidate();
    return geometry;
  }
  resize();
  return {update,setView,dispose(){
    disposed=true;cancelAnimationFrame(frame);observer.disconnect();controls.removeEventListener("change",invalidate);controls.dispose();
    renderer.domElement.removeEventListener("webglcontextlost",contextLost);
    renderer.domElement.removeEventListener("pointerdown",pointerDown);renderer.domElement.removeEventListener("pointerup",pointerUp);
    if(model)disposeTree(model);
    sun.shadow.map?.dispose();
    renderer.dispose();renderer.forceContextLoss();renderer.domElement.remove();
  }};
}
