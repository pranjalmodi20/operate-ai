import next from "@next/eslint-plugin-next";
import { defineConfig } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import typescript from "typescript-eslint";

export default defineConfig({
  files: ["{src,tests}/**/*.{ts,tsx}", "next.config.ts", "playwright.config.ts"],
  extends: [
    typescript.configs.recommended,
    next.configs["core-web-vitals"],
    reactHooks.configs.flat.recommended,
  ],
});
