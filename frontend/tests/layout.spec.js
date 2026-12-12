import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const PHOTO = readFileSync(fileURLToPath(new URL("./fixtures/parking-reference.jpg", import.meta.url)));
async function mockLayout(page) {
  let saved = { version: null, configured: false, name: "Model garage", device_id: "garage-1", slots: [] };
  let saves = 0;
  let failure = false;
  await page.route("**/api/**", async route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (path === "/api/parking/layout") {
      if (req.method() === "GET") return route.fulfill({json: saved});
      saves++;
      if (failure) return route.fulfill({status:422,json:{detail:"Spaces overlap"}});
      const text=req.postDataBuffer().toString();
      const match=text.match(/name="config"\r\n\r\n([^\r]+)\r\n/);
      expect(req.headers()["x-camera-action"]).toBe("layout");
      expect(match).toBeTruthy();
      saved={...JSON.parse(match[1]), version:`v${saves}`,configured:true,image_width:800,image_height:600};
      return route.fulfill({json:saved});
    }
    if (path.endsWith("image.jpg") || path.endsWith("latest.jpg")) return route.fulfill({contentType:"image/jpeg",body:PHOTO});
    if (path.endsWith("/state")) return route.fulfill({json:{connected:true,latest_image:{request_id:"latest"}}});
    if (path === "/api/parking/status") return route.fulfill({json:{layout:saved,occupied_count:1,free_count:saved.slots.length-1,blocked_count:0,
      slots:saved.slots.map((s,i) => ({...s,occupied:i===1,plate:i===1?"30A-88888":null,elapsed_minutes:3,current_fee:0}))}});
    if (path === "/api/sessions") return route.fulfill({json:[]});
    return route.fulfill({status:404,json:{detail:"Unexpected test request"}});
  });
  return { saved:()=>saved, saves:()=>saves, fail:()=>{failure=true;} };
}

async function corners(page, points) {
  const canvas=page.getByTestId("region-canvas");
  for (const [x,y] of points) {
    const box=await canvas.boundingBox();
    await canvas.click({position:{x:x*box.width,y:y*box.height}});
  }
}

test("draw vertical and horizontal spaces, rename, save, reload and show the configured map", async ({page}) => {
  const server=await mockLayout(page);
  await page.goto("/configuration");
  await page.getByRole("button",{name:"Use latest camera photo",exact:true}).click();
  await expect(page.getByTestId("region-canvas")).toBeVisible();
  // Two vertical spaces share x but have different y; third space sits alongside them.
  for (const points of [ [[.1,.1],[.45,.1],[.45,.4],[.1,.4]], [[.1,.5],[.45,.5],[.45,.8],[.1,.8]], [[.55,.1],[.9,.1],[.9,.8],[.55,.8]] ]) {
    await page.getByRole("button",{name:"+ Add space",exact:true}).click();
    await corners(page,points);
  }
  await page.getByLabel("Space name",{exact:true}).fill("Curbside C");
  await page.getByLabel("Area name",{exact:true}).fill("Mixed parking area");
  await page.getByRole("button",{name:"Save parking area",exact:true}).click();
  await expect(page.getByRole("status")).toContainText("Parking area saved");
  expect(server.saves()).toBe(1);
  expect(server.saved().slots).toHaveLength(3);
  expect(server.saved().slots[0].points[0][1]).toBeCloseTo(.1,2);
  expect(server.saved().slots[1].points[0][1]).toBeCloseTo(.5,2);
  await page.reload();
  await expect(page.locator(".region-overlay polygon")).toHaveCount(3);
  await expect(page.getByLabel("Area name",{exact:true})).toHaveValue("Mixed parking area");
  await page.screenshot({path:".tmp/configuration-desktop.png",fullPage:true});
  await page.getByRole("link",{name:"Back to overview",exact:true}).click();
  await expect(page.getByRole("group",{name:"Configured parking map"})).toBeVisible();
  await expect(page.getByRole("button",{name:"P2: 30A-88888",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"P2: 30A-88888",exact:true}).click();
  await expect(page.locator(".configured-slot-detail")).toContainText("30A-88888");
  await expect(page.getByText("3 parking spaces",{exact:true})).toBeVisible();
});

test("upload, undo, cancel, redraw preserving ID, remove and show save validation errors", async ({page}) => {
  const server=await mockLayout(page);
  await page.goto("/configuration");
  await page.locator('input[type="file"]').setInputFiles({name:"parking.jpg",mimeType:"image/jpeg",buffer:PHOTO});
  await expect(page.getByTestId("region-canvas")).toBeVisible();
  await page.getByRole("button",{name:"+ Add space",exact:true}).click();
  await corners(page,[[.1,.1],[.8,.1]]);
  await page.getByRole("button",{name:"Undo corner",exact:true}).click();
  await expect(page.getByText("Corner 2 of 4",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Cancel drawing",exact:true}).click();
  await page.getByRole("button",{name:"+ Add space",exact:true}).click();
  await corners(page,[[.1,.1],[.8,.8],[.8,.1],[.1,.8]]);
  await expect(page.getByRole("alert")).toContainText("four corners");
  await corners(page,[[.1,.1],[.8,.1],[.8,.8],[.1,.8]]);
  await page.getByRole("button",{name:"Redraw space",exact:true}).click();
  await corners(page,[[.2,.2],[.7,.2],[.7,.7],[.2,.7]]);
  await expect(page.locator(".config-region-list button")).toHaveCount(1);
  server.fail();
  await page.getByRole("button",{name:"Save parking area",exact:true}).click();
  await expect(page.getByRole("alert")).toContainText("Spaces overlap");
  await expect(page.getByText("Unsaved changes",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Remove space",exact:true}).click();
  await expect(page.getByRole("button",{name:"Save parking area",exact:true})).toBeDisabled();
});

test("configuration works on mobile without horizontal overflow", async ({page}) => {
  await page.setViewportSize({width:390,height:844});
  await mockLayout(page);
  await page.goto("/configuration");
  await page.getByRole("button",{name:"Use latest camera photo",exact:true}).click();
  await page.getByRole("button",{name:"+ Add space",exact:true}).click();
  await corners(page,[[.1,.1],[.8,.1],[.8,.5],[.1,.5]]);
  await expect(page.locator(".config-region-list button")).toHaveCount(1);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({path:".tmp/configuration-mobile.png",fullPage:true});
});
