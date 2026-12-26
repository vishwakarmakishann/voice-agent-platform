import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

export default defineConfig({
  // Same `@/` alias as tsconfig.json, so tested modules can import from "@/lib/...".
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
});
