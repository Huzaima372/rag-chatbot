// Vercel build: copy the static site to dist/ and inject API_BASE_URL from env.
import { cpSync, mkdirSync, rmSync, writeFileSync } from "node:fs";

const files = ["index.html", "styles.css", "app.js", "config.js", "favicon.svg"];
rmSync("dist", { recursive: true, force: true });
mkdirSync("dist");
for (const f of files) cpSync(f, `dist/${f}`);

const url = (process.env.API_BASE_URL || "").trim().replace(/\/+$/, "");
if (url) {
  writeFileSync("dist/config.js", `window.APP_CONFIG = { API_BASE_URL: ${JSON.stringify(url)} };\n`);
  console.log(`config.js -> API_BASE_URL=${url}`);
} else {
  console.log("API_BASE_URL not set; using the value in config.js");
}
