import test from "node:test";
import assert from "node:assert/strict";
import { cameraRequestError } from "../server/cameraProxy.mjs";

function request(path = "/api/cameras/garage-1/snapshot", overrides = {}) {
  return { url: path, method: "POST", headers: {
    host: "127.0.0.1:5173", origin: "http://127.0.0.1:5173",
    "sec-fetch-site": "same-origin", "x-camera-action": "snapshot", ...overrides,
  } };
}

test("allows the local snapshot action and image/state reads", () => {
  assert.equal(cameraRequestError(request(), true), null);
  for (const path of ["state", "latest.jpg?request_id=abc"]) {
    assert.equal(cameraRequestError({ ...request(`/api/cameras/garage-1/${path}`), method: "GET" }, true), null);
  }
});
test("does not expose production capture, raw preview, sessions, or WS credentials", () => {
  for (const path of ["capture", "preview", "ws", "preview.jpg", "../capture"]) {
    assert.equal(cameraRequestError(request(`/api/cameras/garage-1/${path}`), true)[0], 403);
  }
});
test("rejects cross-origin requests even if the caller knows the action header", () => {
  assert.equal(cameraRequestError(request(undefined, { origin: "https://example.com" }), true)[0], 403);
  assert.equal(cameraRequestError(request(undefined, { "sec-fetch-site": "cross-site" }), true)[0], 403);
  assert.equal(cameraRequestError(request(undefined, { origin: "http://localhost:9999" }), true)[0], 403);
});
test("requires explicit action header and a server-side credential", () => {
  assert.equal(cameraRequestError(request(undefined, { "x-camera-action": undefined }), true)[0], 403);
  assert.equal(cameraRequestError(request(), false)[0], 503);
});
test("does not change non-camera API requests", () => {
  assert.equal(cameraRequestError({ url: "/api/parking/status", method: "GET", headers: {} }, false), null);
});
test("layout saves need same-origin action and server token; reads do not expose the reference without a key", () => {
  const save = { ...request("/api/parking/layout", { "x-camera-action": "layout" }), method: "PUT" };
  assert.equal(cameraRequestError(save, true), null);
  assert.equal(cameraRequestError(save, false)[0], 503);
  assert.equal(cameraRequestError({...save,headers:{...save.headers,origin:"https://example.com"}},true)[0],403);
  assert.equal(cameraRequestError({...save,headers:{...save.headers,"x-camera-action":undefined}},true)[0],403);
  assert.equal(cameraRequestError({url:"/api/parking/layout",method:"GET",headers:{}},false),null);
  assert.equal(cameraRequestError({url:"/api/parking/layout/image.jpg?version=v1",method:"GET",headers:{}},false)[0],503);
});
test("curbside analyzed image is read-only and needs the server token",()=>{
  const req={url:"/api/parking/curbside/image.jpg?analysis_id=a",method:"GET",headers:{}};
  assert.equal(cameraRequestError(req,true),null);
  assert.equal(cameraRequestError(req,false)[0],503);
  assert.equal(cameraRequestError({...req,method:"POST"},true)[0],403);
  assert.equal(cameraRequestError({...req,headers:{origin:"https://example.com"}},true)[0],403);
});
test("device controls require allowlisted verbs, same origin and explicit action headers",()=>{
  const base=request("/api/cameras/garage-1/control",{"x-camera-action":"control"});
  assert.equal(cameraRequestError({...base,method:"GET"},true),null);
  assert.equal(cameraRequestError({...base,method:"PUT"},true),null);
  assert.equal(cameraRequestError(base,true)[0],403);
  assert.equal(cameraRequestError({...base,method:"PUT",headers:{...base.headers,origin:"https://example.com"}},true)[0],403);
  assert.equal(cameraRequestError({...base,method:"PUT",headers:{...base.headers,"x-camera-action":"snapshot"}},true)[0],403);
  const command=request("/api/cameras/garage-1/command",{"x-camera-action":"command"});
  assert.equal(cameraRequestError(command,true),null);
  assert.equal(cameraRequestError(command,false)[0],503);
  assert.equal(cameraRequestError({...command,method:"GET"},true)[0],403);
});
