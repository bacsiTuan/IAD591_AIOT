import {test,expect} from "@playwright/test";

const visit=(id,extra={})=>({id,plate:`30A${String(id).padStart(5,"0")}`,slot:1,space_name:"P1",entered_at:"2026-12-12T21:34:02Z",last_seen_at:"2026-12-12T21:40:00Z",exited_at:"2026-12-12T21:45:00Z",status:"completed",is_parked:true,subscribed:false,released_manually:false,duration_minutes:11,amount:.5,first_snapshot_id:10,last_snapshot_id:12,release_reason:null,...extra});
async function mock(page,{rows=[visit(1,{status:"active",exited_at:null,amount:1}),visit(2,{released_manually:true,release_reason:"Demo complete",first_snapshot_id:null})]}={}){
  const calls=[];let fail=false;
  await page.route("**/api/**",async route=>{
    const req=route.request(),url=new URL(req.url()),p=url.searchParams;
    calls.push({method:req.method(),params:Object.fromEntries(p)});
    if(!url.pathname.endsWith("/api/history"))return route.fulfill({status:404,json:{detail:"Unavailable"}});
    if(fail)return route.fulfill({status:503,json:{detail:"Offline"}});
    let selected=rows.filter(r=>(!p.get("plate")||r.plate===p.get("plate"))&&(!p.get("q")||r.plate.includes(p.get("q").toUpperCase()))&&(p.get("status")==="all"||r.status===p.get("status"))&&(p.get("pass_type")==="all"||r.subscribed===(p.get("pass_type")==="monthly")));
    const active=selected.filter(r=>r.status==="active"),closed=selected.filter(r=>r.status!=="active");
    await route.fulfill({json:{items:selected.slice(+p.get("offset"),+p.get("offset")+(+p.get("limit"))),total:selected.length,offset:+p.get("offset"),limit:+p.get("limit"),stats:{visits:selected.length,vehicles:new Set(selected.map(r=>r.plate)).size,active:active.length,completed:closed.length,closed_fees:closed.reduce((n,r)=>n+r.amount,0),active_estimate:active.reduce((n,r)=>n+r.amount,0)},server_time:"2026-12-12T21:45:00Z",last_analyzed_at:"2026-12-12T21:44:00Z",time_zone:"Asia/Ho_Chi_Minh",currency:"USD",current_mode:"fixed"}});
  });
  return {calls,fail:(v)=>{fail=v;},add:(row)=>rows.push(row)};
}

test("readable visits distinguish active estimates, final fees and Vietnam dates",async({page})=>{
  const fake=await mock(page);await page.goto("/history");
  await expect(page.locator(".history-visit-row")).toHaveCount(2);
  await expect(page.locator(".history-stats")).toContainText("$1.00 current estimate");
  await expect(page.locator(".history-stats > div").last()).toContainText("$0.50");
  await expect(page.locator(".history-visit-row").first()).toContainText("04:34:02");
  await expect(page.locator(".history-visit-row").first()).toContainText("13 Dec 2026");
  await page.getByRole("button",{name:"View details for visit 2",exact:true}).click();
  const details=page.getByRole("region",{name:"Details for visit 2"});
  await expect(details).toContainText("Demo complete");await expect(details).toContainText("Not available");
  await expect(details).toContainText("Payment collection is not recorded");
  expect(fake.calls.every(c=>c.method==="GET")).toBe(true);
  await page.screenshot({path:".tmp/history-desktop.png",fullPage:true});
});

test("search, status, pass and entry dates are sent together; plate links narrow history",async({page})=>{
  const fake=await mock(page);await page.goto("/history");
  await page.getByRole("searchbox",{name:"License plate"}).fill("30A00001");
  await expect(page.locator(".history-visit-row")).toHaveCount(1);
  await page.getByRole("button",{name:"Active",exact:true}).click();
  await page.getByLabel("Pass type",{exact:true}).selectOption("visitor");
  await page.getByLabel("Entry date from",{exact:true}).fill("2026-12-13");
  await page.getByLabel("Entry date to",{exact:true}).fill("2026-12-13");
  await expect.poll(()=>fake.calls.at(-1).params).toMatchObject({q:"30A00001",status:"active",pass_type:"visitor",date_from:"2026-12-13",date_to:"2026-12-13"});
  await page.getByRole("link",{name:"30A00001",exact:true}).click();
  await expect(page).toHaveURL(/history\/30A00001$/);
  await expect.poll(()=>fake.calls.at(-1).params.plate).toBe("30A00001");
  await page.getByRole("button",{name:"Clear filters",exact:true}).click();
  await expect(page).toHaveURL(/history$/);await expect(page.locator(".history-visit-row")).toHaveCount(2);
});

test("pagination keeps totals across pages, then resets for a filter",async({page})=>{
  await mock(page,{rows:Array.from({length:28},(_,i)=>visit(i+1))});await page.goto("/history");
  await expect(page.locator(".history-visit-row")).toHaveCount(25);
  await expect(page.locator(".history-stats > div").first()).toContainText("28");
  await page.getByRole("button",{name:"Next",exact:true}).click();
  await expect(page.locator(".history-visit-row")).toHaveCount(3);
  await expect(page.locator(".history-pagination")).toContainText("Showing 26–28 of 28 visits");
  await page.getByRole("button",{name:"Active",exact:true}).click();
  await expect(page.getByText("No visits match these filters",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Previous",exact:true})).toBeDisabled();
});

test("polling adds visits and failed refresh preserves visible records",async({page})=>{
  await page.clock.install();const fake=await mock(page);await page.goto("/history");
  await expect(page.locator(".history-visit-row")).toHaveCount(2);
  fake.add(visit(3));await page.clock.fastForward(15010);
  await expect(page.locator(".history-visit-row")).toHaveCount(3);
  fake.fail(true);await page.getByRole("button",{name:"Refresh history",exact:true}).click();
  await expect(page.getByRole("alert")).toContainText("Could not refresh history");
  await expect(page.locator(".history-visit-row")).toHaveCount(3);
  fake.fail(false);await page.getByRole("button",{name:"Retry",exact:true}).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("mobile visit cards fit the viewport and expose full details",async({page})=>{
  await page.setViewportSize({width:390,height:844});await mock(page);await page.goto("/history");
  await expect(page.locator(".history-visit-row")).toHaveCount(2);
  await page.getByRole("button",{name:"View details for visit 1",exact:true}).click();
  await expect(page.getByRole("region",{name:"Details for visit 1"})).toContainText("Last detected");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:".tmp/history-mobile.png",fullPage:true});
});
test("old inconsistent timestamps show a warning and do not claim a valid duration",async({page})=>{
  await mock(page,{rows:[visit(1,{exited_at:"2026-12-12T14:35:00Z",duration_minutes:0})]});
  await page.goto("/history");
  await expect(page.locator(".history-visit-row")).toContainText("Check timestamps");
  await expect(page.locator(".history-duration")).toHaveText("—");
  await page.getByRole("button",{name:"View details for visit 1",exact:true}).click();
  await expect(page.getByRole("region",{name:"Details for visit 1"})).toContainText("duration cannot be verified");
});
