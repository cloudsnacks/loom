import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "path";
import pkg from "./package.json" with { type: "json" };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  resolve: {
    // Modified by cloudsnacks (FORK_PATCHES.md): a build that extends Loom
    // points LOOM_EXTENSIONS_ENTRY at the module that registers its extensions.
    alias: [
      ...(process.env.LOOM_EXTENSIONS_ENTRY
        ? [{ find: "@/extensions/installed", replacement: path.resolve(process.env.LOOM_EXTENSIONS_ENTRY) }]
        : []),
      { find: "@", replacement: path.resolve(__dirname, "./src") },
    ],
  },
});
