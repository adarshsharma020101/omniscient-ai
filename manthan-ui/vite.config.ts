import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API is proxied so the browser sees one origin: HttpOnly/SameSite=Lax cookies and CSRF just work.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
