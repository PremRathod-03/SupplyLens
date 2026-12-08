import { defineConfig, loadEnv } from "vite";
import tailwind from "@tailwindcss/vite";
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, "..", "");
  return {
    plugins: [tailwind()],
    server: {
      host: "127.0.0.1",
      port: Number(env.FRONTEND_PORT || 5173),
      strictPort: true,
      proxy: { "/api": "http://127.0.0.1:" + (env.BACKEND_PORT || 8000) },
    },
  };
});
