import { readFileSync } from "node:fs";

export const CAMERA_PATH = /^\/api\/cameras\/[A-Za-z0-9_-]{1,64}\/(state|snapshot|latest\.jpg|control|command)$/;

export function cameraRequestError(request, hasToken) {
  const path = (request.url || "").split("?")[0];
  const layout = path === "/api/parking/layout" || path === "/api/parking/layout/image.jpg";
  const curbsideImage = path === "/api/parking/curbside/image.jpg";
  if (!path.startsWith("/api/cameras") && !layout && !curbsideImage) return null;
  const match = path.match(CAMERA_PATH);
  if (layout || curbsideImage ? !(request.method === "GET" || (request.method === "PUT" && path === "/api/parking/layout"))
    : !match || !( {state:["GET"],snapshot:["POST"],"latest.jpg":["GET"],control:["GET","PUT"],command:["POST"]}[match[1]] || []).includes(request.method)) {
    return [403, "This camera action is not available from the local dashboard."];
  }
  const site = request.headers["sec-fetch-site"];
  if (site && site !== "same-origin" && site !== "none") {
    return [403, "Camera requests must come from this dashboard."];
  }
  const origin = request.headers.origin;
  if (origin) {
    try {
      const parsed = new URL(origin);
      if (parsed.protocol !== "http:" || !["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname)
          || parsed.host !== request.headers.host) throw new Error("Invalid origin");
    } catch {
      return [403, "Camera requests must come from this dashboard."];
    }
  }
  const expectedAction = match?.[1] === "command" ? "command" : match?.[1] === "control" ? "control" : "snapshot";
  if (request.method === "POST" && request.headers["x-camera-action"] !== expectedAction) {
    return [403, "Camera action header is required."];
  }
  if (request.method === "PUT" && request.headers["x-camera-action"] !== (layout ? "layout" : "control")) {
    return [403, "Layout action header is required."];
  }
  if (!hasToken && !(layout && request.method === "GET" && path === "/api/parking/layout")) return [503, "Camera access is not configured on the local dashboard server."];
  return null;
}

export function cameraToken(env, fallbackFile) {
  if (env.CAMERA_WS_TOKEN) return env.CAMERA_WS_TOKEN;
  try {
    const line = readFileSync(fallbackFile, "utf8").split(/\r?\n/)
      .find((value) => value.startsWith("CAMERA_WS_TOKEN="));
    return line ? line.slice("CAMERA_WS_TOKEN=".length).trim().replace(/^(["'])(.*)\1$/, "$2") : "";
  } catch {
    return "";
  }
}

export function localCameraGuard(token) {
  const install = (server) => {
    server.middlewares.use((request, response, next) => {
      const error = cameraRequestError(request, Boolean(token));
      if (!error) return next();
      response.writeHead(error[0], { "Content-Type": "application/json", "Cache-Control": "no-store" });
      response.end(JSON.stringify({ detail: error[1] }));
    });
  };
  return { name: "local-camera-access", configureServer: install, configurePreviewServer: install };
}
