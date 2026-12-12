import {test,expect} from "@playwright/test";

async function setup(page,{offline=false,old=false}={}){
  const calls=[];
  let control={version:"v1",connected:!offline,safety_supported:!old,settings:{auto_capture:false,interval_seconds:60,capture_mode:"analysis",mq2_threshold_mv:1500,mq135_threshold_mv:1500,hysteresis_mv:150,warmup_seconds:120,trigger_seconds:3,clear_seconds:10},telemetry:{config_version:"v1",mq2_mv:650,mq135_mv:800,sensor_alarm:false,test_alarm:false,warming_up:false,silenced:false},telemetry_at:new Date().toISOString(),notification_status:null,events:[]};
  await page.route("**/api/**",async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;
    if(path==="/api/parking/layout")return route.fulfill({json:{configured:true,device_id:"garage-1"}});
    if(path.endsWith("/control")){
      if(request.method()==="PUT") {calls.push({action:"save",headers:request.headers(),settings:request.postDataJSON()});control={...control,settings:request.postDataJSON(),version:"v2"};}
      return route.fulfill({json:control});
    }
    if(path.endsWith("/command")){
      const body=request.postDataJSON();calls.push({...body,headers:request.headers()});
      control={...control,last_command:{action:body.action,status:"requested"}};
      return route.fulfill({status:202,json:{request_id:"fixture-command",status:"requested"}});
    }
    if(path.endsWith("/state"))return route.fulfill({json:{connected:!offline,pending:null,latest_image:null}});
    if(path.endsWith("/status"))return route.fulfill({json:{slots:[],occupied_count:0,free_count:0,blocked_count:0}});
    if(path.endsWith("/sessions"))return route.fulfill({json:[]});
    return route.fulfill({status:404,json:{detail:"Fixture route unavailable"}});
  });
  return {calls,update:(data)=>{control={...control,...data};}};
}

test("save a 60-second photo+AI schedule without calling capture directly",async({page})=>{
  const fake=await setup(page);await page.goto("/");
  await expect(page.getByRole("heading",{name:"Smoke, gas & automatic capture"})).toHaveCount(0);
  await page.getByRole("link",{name:"Devices",exact:true}).click();
  await expect(page).toHaveURL(/\/devices$/);
  await expect(page.getByRole("heading",{name:"Smoke, gas & automatic capture"})).toBeVisible();
  await page.getByLabel("Automatic capture",{exact:true}).check();
  await page.getByRole("button",{name:"Save device settings"}).click();
  await expect(page.getByText(/Automatic capture waits one full interval/)).toBeVisible();
  expect(fake.calls).toHaveLength(1);expect(fake.calls[0].settings.auto_capture).toBe(true);
  expect(fake.calls[0].settings.interval_seconds).toBe(60);
  expect(fake.calls[0].headers["x-camera-action"]).toBe("control");
  await expect(page.getByText("Waiting for device configuration acknowledgement")).toBeVisible();
});

test("alarm test uses an explicit command and waits for hardware acknowledgement",async({page})=>{
  const fake=await setup(page);await page.goto("/devices");
  await page.getByRole("button",{name:"Test alarm · 10 s"}).click();
  expect(fake.calls[0].action).toBe("test_alarm");expect(fake.calls[0].headers["x-camera-action"]).toBe("command");
  await expect(page.getByText(/Command sent. Wait for the device acknowledgement/)).toBeVisible();
  fake.update({last_command:{action:"test_alarm",status:"applied"},notification_status:"sent",telemetry_at:new Date().toISOString(),telemetry:{config_version:"v1",mq2_mv:650,mq135_mv:800,test_alarm:true,sensor_alarm:false}});
  await expect(page.locator(".device-state")).toHaveText("TEST ALARM");
  await expect(page.getByText("test_alarm: applied",{exact:true})).toBeVisible();
  await page.screenshot({path:".tmp/device-controls.png",fullPage:true});
});

test("offline readings stay stale and cannot claim safe or apply alarm commands",async({page})=>{
  await setup(page,{offline:true});await page.goto("/devices");
  await expect(page.locator(".device-state")).toHaveText("Readings unavailable / stale");
  await expect(page.getByRole("button",{name:"Test alarm · 10 s"})).toBeDisabled();
  await expect(page.getByRole("button",{name:"Silence · 60 s"})).toBeDisabled();
});

test("old firmware keeps schedule settings usable but cannot operate the buzzer",async({page})=>{
  await setup(page,{old:true});await page.goto("/devices");
  await expect(page.getByText("Upload the new MQ-2 / MQ-135 firmware",{exact:false})).toBeVisible();
  await expect(page.getByRole("button",{name:"Test alarm · 10 s"})).toBeDisabled();
  await expect(page.getByRole("button",{name:"Save device settings"})).toBeEnabled();
});
