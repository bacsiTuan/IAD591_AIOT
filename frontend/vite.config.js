import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { cameraToken, localCameraGuard } from "./server/cameraProxy.mjs";

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const token = cameraToken(env, fileURLToPath(new URL("../backend/.env.camera", import.meta.url)));
  const target = env.API_PROXY_TARGET || "https://iota-api-ctxt6.ondigitalocean.app/ai-iot";
  const proxy = {
    "/api": {
      target, changeOrigin: true, secure: true,
      configure: (upstream) => {
        upstream.on("proxyReq", (request, incoming) => {
          if (incoming.url?.startsWith("/api/cameras/") || incoming.url?.startsWith("/api/parking/layout")) request.setHeader("X-Camera-Token", token);
        });
      },
    },
  };
  return {
    plugins: [localCameraGuard(token), react()],
    server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
    preview: { host: "127.0.0.1", port: 4173, strictPort: true, proxy },
  };
});
