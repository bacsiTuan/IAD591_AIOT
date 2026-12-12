import { test, expect } from "@playwright/test";

const PHOTO = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="600"><rect width="800" height="600" fill="#183649"/><path d="M200 60V510M400 60V510M600 60V510" stroke="#fff" stroke-width="5"/><rect x="50" y="130" width="100" height="240" rx="30" fill="#c8e2e6"/><rect x="450" y="130" width="100" height="240" rx="30" fill="#d1ab69"/><path d="M0 550H800" stroke="#a34840" stroke-width="100"/><text x="400" y="585" fill="#fff" text-anchor="middle" font-family="sans-serif" font-size="18">Camera test fixture</text></svg>';

async function mockDashboard(page, { connected = true, hasPhoto = true } = {}) {
  let captures = 0;
  let analyses = 0;
  let analyzed = false;
  let upload = null;
  let finishAnalysis;
  const analysisGate = new Promise((resolve) => { finishAnalysis = resolve; });
  let state = {
    device_id: "garage-1", connected, pending: null, last_capture: null,
    latest_image: hasPhoto ? { request_id: "first", received_at: "2026-12-12T02:00:00+00:00", image_bytes: 21877, source: "snapshot" } : null,
  };
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/state")) return route.fulfill({ json: state });
    if (url.pathname.endsWith("/latest.jpg")) return route.fulfill({ contentType: "image/svg+xml", body: PHOTO });
    if (url.pathname.endsWith("/snapshot")) {
      captures++;
      expect(route.request().headers()["x-camera-action"]).toBe("snapshot");
      state = { ...state, pending: { request_id: "new-photo", status: "requested", mode: "snapshot" } };
      return route.fulfill({ status: 202, json: { request_id: "new-photo", mode: "snapshot" } });
    }
    if (url.pathname === "/api/parking/check") {
      analyses++;
      upload = { type: route.request().headers()["content-type"], body: route.request().postDataBuffer().toString() };
      const success = await analysisGate;
      if (!success) return route.fulfill({ status: 502, json: { detail: "Mock AI unavailable" } });
      analyzed = true;
      return route.fulfill({ json: { snapshot_id: 42, slots: [], events: {} } });
    }
    if (url.pathname === "/api/parking/status" && analyzed) return route.fulfill({ json: {
      occupied_count: 1, free_count: 2, blocked_count: 1, updated_at: "2026-12-12T09:01:00",
      slots: [1, 2, 3, 4].map((slot) => ({ slot, occupied: slot === 2,
        plate: slot === 2 ? "29A-99999" : null, blocker: slot === 3 ? "Box" : null,
        entered_at: "2026-12-12T09:01:00", elapsed_minutes: 0, current_fee: 0, is_parked: false })),
    } });
    if (url.pathname === "/api/parking/status") return route.fulfill({ json: {
      occupied_count: 2, free_count: 2, blocked_count: 0, updated_at: "2026-12-12T09:00:00",
      slots: [1, 2, 3, 4].map((slot) => ({ slot, occupied: slot === 1 || slot === 3,
        plate: slot === 1 ? "30A-12345" : slot === 3 ? "51B-56789" : null,
        entered_at: "2026-12-12T08:00:00", elapsed_minutes: 60, current_fee: 1, is_parked: true })),
    } });
    if (url.pathname === "/api/sessions") return route.fulfill({ json: [] });
    return route.fulfill({ status: 404, json: { detail: "Unexpected API request in test" } });
  });
  return {
    count: () => captures,
    analysisCount: () => analyses,
    upload: () => upload,
    finishAnalysis,
    connect: (value) => { state = { ...state, connected: value }; },
    complete: () => { state = { ...state, pending: null,
      last_capture: { request_id: "new-photo", status: "completed", mode: "snapshot" },
      latest_image: { request_id: "new-photo", received_at: "2026-12-12T02:01:00+00:00", image_bytes: 24000, source: "snapshot" } }; },
    fail: () => { state = { ...state, pending: null,
      last_capture: { request_id: "new-photo", status: "error", code: "device_capture_failed" } }; },
  };
}

test("one click captures once, replaces the photo and keeps it after reload", async ({ page }) => {
  const camera = await mockDashboard(page);
  await page.goto("/");
  const photo = page.getByAltText("Latest photo received from the parking camera");
  await expect(photo).toBeVisible();
  const firstUrl = await photo.getAttribute("src");
  await page.getByRole("button", { name: "Test camera", exact: true }).click();
  await expect(page.getByRole("button", { name: "Capturing…", exact: true })).toBeDisabled();
  expect(camera.count()).toBe(1);
  camera.complete();
  await expect(page.getByText("New photo received and saved.")).toBeVisible();
  await expect(photo).not.toHaveAttribute("src", firstUrl);
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeEnabled();
  expect(camera.count()).toBe(1);
  await page.reload();
  await expect(photo).toBeVisible();
  await expect(page.getByText(/23.4 KB/)).toBeVisible();
  expect(camera.count()).toBe(1);
});

test("AI uses the displayed photo exactly once and immediately refreshes the parking model", async ({ page }) => {
  const camera = await mockDashboard(page, { connected: false });
  await page.goto("/");
  const photo = page.getByAltText("Latest photo received from the parking camera");
  await expect(photo).toBeVisible();
  const oldPhoto = await photo.getAttribute("src");
  await page.getByRole("button", { name: "Analyze AI", exact: true }).click();
  await expect(page.getByRole("button", { name: "Analyzing…", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeDisabled();
  expect(camera.analysisCount()).toBe(1);
  expect(camera.count()).toBe(0);
  expect(camera.upload().type).toContain("multipart/form-data; boundary=");
  expect(camera.upload().body).toContain('name="image"; filename="parking-first.jpg"');
  expect(camera.upload().body).toContain(PHOTO);
  camera.finishAnalysis(true);
  await expect(page.getByText("AI analysis complete. Parking layout updated.")).toBeVisible();
  await expect(page.locator(".garage .slot").nth(0)).toContainText("FREE");
  await expect(page.locator(".garage .slot").nth(1)).toContainText("29A-99999");
  await expect(page.locator(".garage .slot").nth(2)).toContainText("BLOCKED");
  await expect(page.locator(".garage .slot").nth(2)).toContainText("Box");
  await expect(page.locator(".stat-occupied strong")).toHaveText("1");
  await expect(photo).toHaveAttribute("src", oldPhoto);
  expect(camera.analysisCount()).toBe(1);
  await page.screenshot({ path: ".tmp/ai-dashboard.png", fullPage: true });
});

test("AI failure preserves the photo and parking model and does not retry automatically", async ({ page }) => {
  const camera = await mockDashboard(page);
  await page.goto("/");
  const photo = page.getByAltText("Latest photo received from the parking camera");
  await expect(photo).toBeVisible();
  const oldPhoto = await photo.getAttribute("src");
  await page.getByRole("button", { name: "Analyze AI", exact: true }).click();
  await expect(page.getByRole("button", { name: "Analyzing…", exact: true })).toBeDisabled();
  camera.finishAnalysis(false);
  await expect(page.getByRole("alert")).toContainText("AI analysis failed");
  await expect(page.locator(".garage .slot").nth(0)).toContainText("30A-12345");
  await expect(page.locator(".stat-occupied strong")).toHaveText("2");
  await expect(photo).toHaveAttribute("src", oldPhoto);
  await expect(page.getByRole("button", { name: "Analyze AI", exact: true })).toBeEnabled();
  expect(camera.analysisCount()).toBe(1);
});

test("AI is disabled until there is a decoded photo", async ({ page }) => {
  const camera = await mockDashboard(page, { hasPhoto: false });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Analyze AI", exact: true })).toBeDisabled();
  expect(camera.analysisCount()).toBe(0);
});

test("offline camera preserves the previous photo and disables capture", async ({ page }) => {
  const camera = await mockDashboard(page, { connected: false });
  await page.goto("/");
  await expect(page.getByAltText("Latest photo received from the parking camera")).toBeVisible();
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeDisabled();
  await expect(page.getByText("Camera is offline. Its last saved photo stays available.")).toBeVisible();
  camera.connect(true);
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeEnabled();
  expect(camera.count()).toBe(0);
});

test("capture failure keeps the old photo and offers a manual retry", async ({ page }) => {
  const camera = await mockDashboard(page);
  await page.goto("/");
  const photo = page.getByAltText("Latest photo received from the parking camera");
  await expect(photo).toBeVisible();
  const old = await photo.getAttribute("src");
  await page.getByRole("button", { name: "Test camera", exact: true }).click();
  await expect(page.getByRole("button", { name: "Capturing…", exact: true })).toBeDisabled();
  camera.fail();
  await expect(page.getByRole("alert")).toContainText("camera could not take a photo");
  await expect(photo).toHaveAttribute("src", old);
  await expect(page.getByRole("button", { name: "Test camera", exact: true })).toBeEnabled();
  expect(camera.count()).toBe(1);
});

test("mobile layout puts the real photo above all four model spaces without horizontal overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockDashboard(page);
  await page.goto("/");
  const photo = page.getByAltText("Latest photo received from the parking camera");
  await expect(photo).toBeVisible();
  await expect(page.locator(".garage .slot")).toHaveCount(4);
  const imageBox = await photo.boundingBox();
  const modelBox = await page.getByRole("heading", { name: "Parking layout", exact: true }).boundingBox();
  expect(imageBox.y).toBeLessThan(modelBox.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  await page.screenshot({ path: ".tmp/mobile-dashboard.png", fullPage: true });
});
