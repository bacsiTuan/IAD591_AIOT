import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

test("local proxy authenticates upstream, blocks production/cross-origin actions and keeps the key out of client JS", async () => {
  const calls = [];
  const fakeKey = "proxy-integration-key-not-a-real-secret";
  const upstream = http.createServer((request, response) => {
    calls.push({ method: request.method, url: request.url, key: request.headers["x-camera-token"] });
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end('{"ok":true}');
  });
  await new Promise((resolve) => upstream.listen(0, "127.0.0.1", resolve));
  const savedKey = process.env.CAMERA_WS_TOKEN;
  const savedTarget = process.env.API_PROXY_TARGET;
  process.env.CAMERA_WS_TOKEN = fakeKey;
  process.env.API_PROXY_TARGET = `http://127.0.0.1:${upstream.address().port}/ai-iot`;
  let vite;
  try {
    vite = await createServer({ logLevel: "silent", server: { host: "127.0.0.1", port: 0, strictPort: false } });
    await vite.listen();
    const base = `http://127.0.0.1:${vite.httpServer.address().port}`;
    const state = await fetch(base + "/api/cameras/garage-1/state");
    assert.equal(state.status, 200);
    assert.deepEqual(calls[0], { method: "GET", url: "/ai-iot/api/cameras/garage-1/state", key: fakeKey });
    const photo = await fetch(base + "/api/cameras/garage-1/snapshot", {
      method: "POST", headers: { Origin: base, "X-Camera-Action": "snapshot" },
    });
    assert.equal(photo.status, 200);
    assert.equal(calls[1].method, "POST");
    const curbside = await fetch(base + "/api/parking/curbside/image.jpg?analysis_id=test");
    assert.equal(curbside.status,200);
    assert.deepEqual(calls[2],{method:"GET",url:"/ai-iot/api/parking/curbside/image.jpg?analysis_id=test",key:fakeKey});
    const saveLayout = await fetch(base+"/api/parking/layout",{method:"PUT",headers:{Origin:base,"X-Camera-Action":"layout"}});
    assert.equal(saveLayout.status,200);
    assert.equal(calls[3].key,fakeKey);
    const count = calls.length;
    for (const [path, headers] of [
      ["snapshot", { Origin: "https://example.com", "X-Camera-Action": "snapshot" }],
      ["snapshot", { Origin: base }],
      ["capture", { Origin: base, "X-Camera-Action": "snapshot" }],
    ]) {
      assert.equal((await fetch(base + "/api/cameras/garage-1/" + path, { method: "POST", headers })).status, 403);
    }
    assert.equal(calls.length, count);
    assert.equal((await (await fetch(base + "/src/api.js")).text()).includes(fakeKey), false);
    const keyFile = fileURLToPath(new URL("../../backend/.env.camera", import.meta.url)).replaceAll("\\", "/");
    assert.equal((await fetch(base + "/@fs/" + keyFile)).status, 403);
  } finally {
    await vite?.close();
    await new Promise((resolve) => upstream.close(resolve));
    if (savedKey === undefined) delete process.env.CAMERA_WS_TOKEN; else process.env.CAMERA_WS_TOKEN = savedKey;
    if (savedTarget === undefined) delete process.env.API_PROXY_TARGET; else process.env.API_PROXY_TARGET = savedTarget;
  }
});
