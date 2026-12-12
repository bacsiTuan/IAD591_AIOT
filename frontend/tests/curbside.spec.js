import {test,expect} from "@playwright/test";
import {readFileSync} from "node:fs";
const FIXTURE=JSON.parse(readFileSync(new URL("./fixtures/curbside.json",import.meta.url),"utf8"));
const PHOTO=readFileSync(new URL("./fixtures/curbside-reference.jpg",import.meta.url));

async function mockCurbside(page,{observed=true,calibrated=true,partial=false}={}) {
  let layout=structuredClone(FIXTURE.layout),result=observed?structuredClone(FIXTURE.result):null;
  if(!calibrated){layout.curbside.length_m=null;if(result){result.calibrated=false;result.length_m=null;result.required_length_m=null;result.summary.suitable_gaps=null;result.summary.estimated_capacity=null;result.gaps.forEach(g=>{g.length_m=null;g.suitable=null;g.estimated_capacity=null;});}}
  if(partial && result){result.coverage="partial";result.gaps=[];result.summary.observed_gaps=0;result.summary.suitable_gaps=0;result.summary.uncertain_regions=1;
    result.unknown_regions=[{start:0,end:1,fraction:1,length_m:20,image_points:layout.slots[0].points,ground_points:[[0,0],[1,0],[1,1],[0,1]],reason:"Hidden behind foreground car"}];}
  let analyses=0,saves=0,fail=false,finish;
  const gate=new Promise(resolve=>{finish=resolve;});
  await page.route("**/api/**",async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==="/api/parking/layout"){
      if(request.method()==="GET")return route.fulfill({json:layout});
      saves++;
      const body=request.postDataBuffer().toString(),match=body.match(/name="config"\r\n\r\n([^\r]+)\r\n/);
      layout={...JSON.parse(match[1]),configured:true,version:"saved-layout",image_width:800,image_height:600};
      return route.fulfill({json:layout});
    }
    if(path==="/api/parking/status")return route.fulfill({json:{layout,mode:"curbside",curbside:result,slots:[],occupied_count:result?.summary.vehicles || 0,free_count:result?.summary.suitable_gaps || 0,blocked_count:result?.summary.uncertain_regions || 0,updated_at:result?.captured_at}});
    if(path==="/api/sessions")return route.fulfill({json:[]});
    if(path.endsWith("/state"))return route.fulfill({json:{connected:true,pending:null,latest_image:{request_id:"camera-photo",received_at:"2026-12-12T02:00:00Z",image_bytes:PHOTO.length}}});
    if(path.endsWith(".jpg"))return route.fulfill({contentType:"image/jpeg",body:PHOTO});
    if(path==="/api/parking/check"){
      analyses++;expect(request.postDataBuffer().includes(PHOTO)).toBeTruthy();await gate;
      if(fail)return route.fulfill({status:502,json:{detail:"Mock vision unavailable"}});
      result=structuredClone(FIXTURE.result);
      return route.fulfill({json:{mode:"curbside",snapshot_id:null,curbside:result,captured_at:result.captured_at,slots:[],events:{}}});
    }
    return route.fulfill({status:404,json:{detail:"Unexpected test request"}});
  });
  return {layout:()=>layout,analyses:()=>analyses,saves:()=>saves,finish,fail:()=>{fail=true;finish();}};
}

test("draw one curb strip, calibrate its measured length, save and restore the mode",async({page})=>{
  const server=await mockCurbside(page);
  await page.goto("/configuration");
  await expect(page.getByLabel("Parking mode",{exact:true})).toHaveValue("curbside");
  await expect(page.getByLabel("Measured curb length",{exact:true})).toHaveValue("20");
  await page.getByLabel("Parking mode",{exact:true}).selectOption("fixed");
  await expect(page.locator(".region-overlay polygon")).toHaveCount(0);
  await page.getByLabel("Parking mode",{exact:true}).selectOption("curbside");
  await expect(page.getByLabel("Measured curb length",{exact:true})).toHaveValue("20");
  await expect(page.locator(".region-overlay polygon")).toHaveCount(1);
  await page.getByRole("button",{name:"Use latest camera photo",exact:true}).click();
  await page.locator(".config-region-list button").click();
  await page.getByRole("button",{name:"Redraw strip",exact:true}).click();
  const canvas=page.getByTestId("region-canvas");
  for(const [x,y] of FIXTURE.layout.slots[0].points){const box=await canvas.boundingBox();await canvas.click({position:{x:x*box.width,y:y*box.height}});}
  await expect(page.locator(".region-overlay polygon")).toHaveCount(1);
  await expect(page.getByRole("button",{name:"+ Draw curb strip",exact:true})).toBeDisabled();
  await page.getByLabel("Measured curb length",{exact:true}).fill("25");
  await page.getByLabel("Target vehicle length",{exact:true}).fill("4.8");
  await page.getByRole("button",{name:"Save parking area",exact:true}).click();
  await expect(page.getByRole("status")).toContainText("Parking area saved");
  expect(server.layout().mode).toBe("curbside");expect(server.layout().curbside.length_m).toBe(25);
  expect(server.layout().curbside.vehicle_length_m).toBe(4.8);expect(server.saves()).toBe(1);
  await page.reload();
  await expect(page.getByLabel("Measured curb length",{exact:true})).toHaveValue("25");
  await expect(page.locator(".region-overlay .curbside-corner-label")).toHaveCount(4);
  await page.screenshot({path:".tmp/curbside-configuration.png",fullPage:true});
});

test("AI detects gaps from the displayed photo and updates the analyzed image and real 3D view",async({page})=>{
  const server=await mockCurbside(page,{observed:false});
  await page.goto("/");
  await expect(page.getByRole("heading",{name:"Curbside gaps",exact:true})).toBeVisible();
  await expect(page.getByText("Ready for a curbside survey",{exact:true})).toBeVisible();
  await expect(page.getByAltText("Latest photo received from the parking camera")).toBeVisible();
  await page.getByRole("button",{name:"Analyze AI",exact:true}).click();
  await expect(page.getByRole("button",{name:"Analyzing…",exact:true})).toBeDisabled();
  server.finish();
  await expect(page.getByText("Curbside analysis complete. Observed gaps and 3D view updated.",{exact:true})).toBeVisible();
  await expect(page.getByAltText("Exact image used for curbside gap analysis")).toBeVisible();
  await expect(page.locator(".curbside-gap-table tbody tr")).toHaveCount(3);
  await expect(page.locator(".curbside-gap-table")).toContainText("Too short");
  await expect(page.locator(".curbside-gap-table")).toContainText("6.0 m");
  await expect(page.locator(".stat-available strong")).toHaveText("2");
  await expect(page.getByRole("button",{name:"Top view",exact:true})).toBeEnabled();
  await expect(page.getByRole("img",{name:"Interactive 3D parking scene",exact:true})).toBeVisible();
  await expect(page.locator(".curbside-overlay-stage .curbside-gap")).toHaveCount(3);
  expect(server.analyses()).toBe(1);
  await page.locator(".curbside-results").screenshot({path:".tmp/curbside-results.png"});
  await page.reload();
  await expect(page.getByAltText("Exact image used for curbside gap analysis")).toBeVisible();
  expect(server.analyses()).toBe(1);
});

test("uncalibrated gaps report relative lengths and never claim a vehicle fits",async({page})=>{
  await mockCurbside(page,{calibrated:false});await page.goto("/");
  await expect(page.getByText("Relative gaps · not calibrated",{exact:true})).toBeVisible();
  await expect(page.locator(".curbside-gap-table")).toContainText("30.0% of curb");
  await expect(page.locator(".curbside-gap-table")).not.toContainText("Potential fit");
  await expect(page.locator(".stat-available strong")).toHaveText("—");
  await expect(page.locator(".curbside-overlay-stage .curbside-gap.fits")).toHaveCount(0);
});

test("hidden curb is marked uncertain instead of free and AI failure keeps the last survey",async({page})=>{
  const server=await mockCurbside(page,{partial:true});await page.goto("/");
  await expect(page.getByText("No visible free interval could be established in this survey.",{exact:true})).toBeVisible();
  await expect(page.getByAltText("Exact image used for curbside gap analysis")).toBeVisible();
  await expect(page.locator(".curbside-overlay-stage .curbside-unknown")).toHaveCount(1);
  await expect(page.locator(".curbside-overlay-stage .curbside-gap")).toHaveCount(0);
  await expect(page.locator(".stat-available strong")).toHaveText("0");
  await page.getByRole("button",{name:"Analyze AI",exact:true}).click();server.fail();
  await expect(page.getByRole("alert")).toContainText("AI analysis failed");
  await expect(page.getByText("No visible free interval could be established in this survey.",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Release slot",exact:true})).toHaveCount(0);
  expect(server.analyses()).toBe(1);
});

test("curbside overlay, gap table and 3D viewer fit mobile screens",async({page})=>{
  await page.setViewportSize({width:390,height:844});await mockCurbside(page);await page.goto("/");
  await expect(page.getByAltText("Exact image used for curbside gap analysis")).toBeVisible();
  await expect(page.getByRole("button",{name:"Top view",exact:true})).toBeEnabled();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();
  await page.locator(".curbside-results").screenshot({path:".tmp/curbside-mobile.png"});
});

test("curbside fallback map preserves uncalibrated and too-short semantics without WebGL",async({page})=>{
  await page.addInitScript(()=>{
    const get=HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext=function(type,...args){return String(type).startsWith("webgl")?null:get.call(this,type,...args);};
  });
  await mockCurbside(page,{calibrated:false});await page.goto("/");
  await expect(page.locator(".parking3d-fallback")).toBeVisible();
  await expect(page.locator(".configured-map")).toContainText("Needs length calibration");
  await expect(page.locator(".configured-map")).not.toContainText("Available");
  await expect(page.locator(".curbside-overlay-stage .curbside-gap.fits")).toHaveCount(0);
});
