import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Solo para `npm run dev`: apunta al nginx del compose, que ya enruta /api al gateway.
  server: { proxy: { "/api": "http://localhost:8080" } },
});
