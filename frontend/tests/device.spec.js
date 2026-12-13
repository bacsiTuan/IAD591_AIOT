import {test,expect} from "@playwright/test";

async function setup(page,{offline=false,old=false,pcb=!old}={}){
  const calls=[];
  let control={version:"v1",connected:!offline,safety_supported:!old,settings:{auto_capture:false,interval_seconds:60,capture_mode:"analysis",mq2_threshold_mv:1500,mq135_threshold_mv:1500,hysteresis_mv:150,warmup_seconds:120,trigger_seconds:3,clear_seconds:10},telemetry:{config_version:"v1",mq2_mv:650,mq135_mv:800,sensor_alarm:false,test_alarm:false,warming_up:false,silenced:false},telemetry_at:new Date().toISOString(),notification_status:null,events:[]};
  if(pcb) control={...control,safety_version:2,telemetry:{...control.telemetry,hardware_profile:"pcb-v2.1.1-float",mq135_mv:null,temperature_valid:true,temperature_c:26.5,float_level:1,float_ready:true,float_wet:false,flood_alarm:false,flood_test:false,gate_state:"closed_assumed",gate_angle:10,servo_ok:true,lcd_ok:true}};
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
  return {calls,update:(data)=>{control={...control,...data};},updateReading:(data)=>{control={...control,telemetry_at:new Date().toISOString(),telemetry:{...control.telemetry,...data}};}};
}

test("save a 60-second photo+AI schedule without calling capture directly",async({page})=>{
  const fake=await setup(page);await page.goto("/");
  await expect(page.getByRole("heading",{name:"Fire, flood & automatic capture"})).toHaveCount(0);
  await page.getByRole("link",{name:"Devices",exact:true}).click();
  await expect(page).toHaveURL(/\/devices$/);
  await expect(page.getByRole("heading",{name:"Fire, flood & automatic capture"})).toBeVisible();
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
  await expect(page.getByText("Upload the PCB float / LCD firmware",{exact:false})).toBeVisible();
  await expect(page.getByRole("button",{name:"Test alarm · 10 s"})).toBeDisabled();
  await expect(page.getByRole("button",{name:"Save device settings"})).toBeEnabled();
});

test("PCB telemetry shows temperature, LCD and estimated gate; wet float prevents lowering",async({page})=>{
  const fake=await setup(page);await page.goto("/devices");
  await expect(page.getByText("26.5 °C",{exact:true})).toBeVisible();
  await expect(page.getByText("MQ-135 (legacy firmware)",{exact:true})).toHaveCount(0);
  fake.updateReading({flood_alarm:true,float_wet:true,float_level:0,gate_state:"raised_assumed",gate_angle:100});
  await expect(page.locator(".device-state")).toHaveText("FLOOD ALERT");
  await expect(page.getByText("Raised (estimated)",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Lower gate · dry only"})).toBeDisabled();
  await expect(page.getByText("Idle",{exact:true})).toBeVisible(); // Flood sound already ended; alert still visible.
  fake.updateReading({sensor_alarm:true,buzzer_on:true});
  await expect(page.locator(".device-state")).toHaveText("FIRE + FLOOD ALERT");
  await expect(page.getByText("Alarm pattern active",{exact:true})).toBeVisible();
});

test("flood test and guarded gate reset use explicit commands and show device rejection",async({page})=>{
  const fake=await setup(page);await page.goto("/devices");
  await page.getByRole("button",{name:"Test flood · moves gate"}).click();
  expect(fake.calls[0].action).toBe("test_flood");
  fake.updateReading({flood_test:true,flood_alarm:true,gate_state:"raising"});
  await expect(page.locator(".device-state")).toHaveText("FLOOD TEST");
  await expect(page.getByRole("button",{name:"Lower gate · dry only"})).toBeDisabled();
  fake.updateReading({flood_test:false,flood_alarm:false,gate_state:"raised_assumed"});
  await expect(page.getByRole("button",{name:"Lower gate · dry only"})).toBeEnabled();
  await page.getByRole("button",{name:"Lower gate · dry only"}).click();
  expect(fake.calls[1].action).toBe("reset_gate");
  fake.update({last_command:{action:"reset_gate",status:"rejected",reason:"Float is wet"}});
  await expect(page.getByText("reset_gate: rejected — Float is wet",{exact:true})).toBeVisible();
});

test("PCB configuration saves float polarity, temperature and servo calibration",async({page})=>{
  const fake=await setup(page);await page.goto("/devices");
  await page.getByText("Sensor thresholds & warm-up",{exact:true}).click();
  await page.getByLabel("Temperature alarm (°C)",{exact:true}).fill("65.5");
  await page.getByLabel("Water alarm input level",{exact:true}).selectOption("1");
  await page.getByLabel("Gate raised angle (degrees)",{exact:true}).fill("95");
  await page.getByRole("button",{name:"Save device settings"}).click();
  await expect(page.getByText(/Saved. Automatic capture is stopped/)).toBeVisible();
  expect(fake.calls[0].settings.temperature_threshold_c).toBe(65.5);
  expect(fake.calls[0].settings.float_wet_level).toBe(1);
  expect(fake.calls[0].settings.servo_raised_angle).toBe(95);
});

test("missing temperature never displays a zero-degree valid reading",async({page})=>{
  const fake=await setup(page);await page.goto("/devices");
  fake.updateReading({temperature_c:null,temperature_valid:false,lcd_ok:false});
  await expect(page.locator(".device-state")).toHaveText("Temperature sensor unavailable");
  await expect(page.getByText("Sensor missing / invalid",{exact:true})).toBeVisible();
  await expect(page.getByText("Not detected",{exact:true})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.screenshot({path:".tmp/pcb-devices-mobile.png",fullPage:true});
});

test("Telegram demo hides buzzer actions and labels separate fire and flood tests",async({page})=>{
  const fake=await setup(page);
  fake.updateReading({buzzer_enabled:false,lcd_enabled:false,lcd_ok:null,buzzer_on:false});
  await page.goto("/devices");
  await expect(page.getByText("Disabled",{exact:true})).toHaveCount(2);
  await expect(page.getByRole("button",{name:"Silence · 60 s"})).toHaveCount(0);
  await expect(page.getByRole("button",{name:"Resume buzzer"})).toHaveCount(0);
  await page.getByRole("button",{name:"Test fire · Telegram",exact:true}).click();
  expect(fake.calls[0].action).toBe("test_alarm");
  await page.getByRole("button",{name:"Test flood · Telegram + gate",exact:true}).click();
  expect(fake.calls[1].action).toBe("test_flood");
  await expect(page.getByText(/Telegram alerts need Wi-Fi and the backend/)).toBeVisible();
});
