import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/health": "http://127.0.0.1:8000",
      "/crawl": "http://127.0.0.1:8000",
      "/process": "http://127.0.0.1:8000",
      "/manual": "http://127.0.0.1:8000",
      "/runs": "http://127.0.0.1:8000",
      "/documents": "http://127.0.0.1:8000",
      "/evaluation": "http://127.0.0.1:8000",
      "/content": "http://127.0.0.1:8000",
      "/resources": "http://127.0.0.1:8000",
      "/sites": "http://127.0.0.1:8000"
    }
  }
});
