import { test, expect } from "@playwright/test";

const region=(slot,name,x,y,w,h)=>({slot,name,points:[[x,y],[x+w,y],[x+w,y+h],[x,y+h]]});
async function mockParking(page) {
  let layout={configured:true,version:"vertical",name:"Configured 3D test",device_id:"garage-1",image_width:800,image_height:600,
    slots:[region(1,"Near curb",.25,.05,.4,.4),region(6,"Far curb",.25,.55,.4,.4)]};
  let occupied=true,blocked=false,writes=0;
  await page.route("**/api/**",route=>{
    const path=new URL(route.request().url()).pathname;
    if(route.request().method()!=="GET")writes++;
    if(path==="/api/parking/status")return route.fulfill({json:{layout,occupied_count:occupied?1:0,blocked_count:blocked?1:0,free_count:layout.slots.length-(occupied?1:0)-(blocked?1:0),
      slots:layout.slots.map((r,i)=>({...r,occupied:i===1 && occupied,plate:i===1 && occupied?"30A-66666":null,blocker:i===0 && blocked?"Traffic barrier":null,
        entered_at:"2026-12-12T09:00:00",elapsed_minutes:12,current_fee:1,is_parked:true}))}});
    if(path==="/api/sessions")return route.fulfill({json:[]});
    if(path.endsWith("/state"))return route.fulfill({json:{connected:false,pending:null,latest_image:null}});
    return route.fulfill({status:404,json:{detail:"Unexpected test request"}});
  });
  return {horizontal(){layout={...layout,version:"horizontal",slots:[region(1,"Near curb",.05,.3,.35,.35),region(6,"Far curb",.6,.3,.35,.35),
    {slot:12,name:"Angled bay",points:[[.35,.01],[.5,.04],[.45,.23],[.3,.2]]}]};},
    clear(){occupied=false;blocked=true;},writes:()=>writes};
}

async function expectWebGL(page) {
  await expect(page.getByRole("button",{name:"Top view",exact:true})).toBeEnabled();
  const canvas=page.getByRole("img",{name:"Interactive 3D parking scene",exact:true});
  await expect(canvas).toBeVisible();
  expect(await canvas.evaluate(element=>{const gl=element.getContext("webgl2");return Boolean(gl && !gl.isContextLost());})).toBeTruthy();
  return canvas;
}

test("real 3D scene follows vertical, horizontal and angled saved layouts and stays interactive",async({page})=>{
  const errors=[];page.on("pageerror",e=>errors.push(e.message));
  const server=await mockParking(page);
  await page.goto("/");
  const canvas=await expectWebGL(page);
  await page.getByRole("button",{name:"Top view",exact:true}).click();
  await expect(page.getByRole("button",{name:"Top view",exact:true})).toHaveAttribute("aria-pressed","true");
  // Pick the lower of two vertical spaces directly in the canvas (raycasting).
  const box=await canvas.boundingBox();
  await canvas.click({position:{x:box.width*.5,y:box.height*.64}});
  await expect(page.getByRole("button",{name:"Far curb: 30A-66666",exact:true})).toHaveAttribute("aria-pressed","true");
  await expect(page.locator(".configured-slot-detail")).toContainText("30A-66666");
  await page.getByRole("button",{name:"3D view",exact:true}).click();
  const view=page.locator(".parking3d-model");
  await view.screenshot({path:".tmp/parking3d-vertical.png"});
  const sameCanvas=await canvas.getAttribute("aria-label");
  server.horizontal();
  await page.getByRole("button",{name:"Refresh data",exact:true}).click();
  await expect(page.getByRole("button",{name:"Angled bay: Available",exact:true})).toBeVisible();
  await expect(page.getByText("3 spaces · 1 vehicle",{exact:true})).toBeVisible();
  await expect(canvas).toHaveAttribute("aria-label",sameCanvas);
  await expect(page.locator(".parking3d-viewport canvas")).toHaveCount(1);
  await view.screenshot({path:".tmp/parking3d-mixed.png"});
  const start=await canvas.boundingBox();
  await page.mouse.move(start.x+start.width*.5,start.y+start.height*.5);
  await page.mouse.down();await page.mouse.move(start.x+start.width*.65,start.y+start.height*.6,{steps:8});await page.mouse.up();
  await canvas.hover();await page.mouse.wheel(0,-180);
  await page.getByRole("button",{name:"Reset view",exact:true}).click();
  server.clear();await page.getByRole("button",{name:"Refresh data",exact:true}).click();
  await expect(page.getByRole("button",{name:"Near curb: Blocked",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Far curb: Available",exact:true})).toBeVisible();
  await expect(page.getByText("3 spaces · 0 vehicles",{exact:true})).toBeVisible();
  await expectWebGL(page);
  expect(errors).toEqual([]);expect(server.writes()).toBe(0);
});

test("3D stays usable on mobile with visible details and no horizontal overflow",async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const server=await mockParking(page);
  await page.goto("/");
  await expectWebGL(page);
  await page.getByRole("button",{name:"Far curb: 30A-66666",exact:true}).click();
  await expect(page.locator(".configured-slot-detail")).toContainText("30A-66666");
  await expect(page.locator(".configured-slot-detail .release-btn")).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();
  await page.locator(".parking3d-model").screenshot({path:".tmp/parking3d-mobile.png"});
  expect(server.writes()).toBe(0);
});

test("WebGL-unavailable devices retain a selectable map and parking details",async({page})=>{
  await page.addInitScript(()=>{
    const original=HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext=function(type,...args){return String(type).startsWith("webgl")?null:original.call(this,type,...args);};
  });
  const server=await mockParking(page);await page.goto("/");
  await expect(page.getByRole("status")).toContainText("3D graphics are unavailable");
  await page.getByRole("button",{name:"Far curb: 30A-66666",exact:true}).click();
  await expect(page.locator(".configured-slot-detail")).toContainText("30A-66666");
  await expect(page.getByRole("button",{name:"3D view",exact:true})).toBeDisabled();
  expect(server.writes()).toBe(0);
});
