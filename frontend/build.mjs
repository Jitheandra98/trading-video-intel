// Fallback production build with esbuild (works on Node builds without ICU, where Vite cannot run).
// Usage: node build.mjs [--watch]
import * as esbuild from "esbuild";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";

const watch = process.argv.includes("--watch");
const BUILD = Date.now().toString(36);   // cache-busting: browsers fetch the new bundle after every build
rmSync("dist", { recursive: true, force: true });
mkdirSync("dist/assets", { recursive: true });
writeFileSync("dist/index.html", `<!doctype html>
<html lang="en"><head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Trading Video Intelligence</title><link rel="stylesheet" href="/assets/main.css?v=${BUILD}" /></head>
<body><div id="root"></div><script type="module" src="/assets/main.js?v=${BUILD}"></script></body></html>`);
const opts = {
  entryPoints: ["src/main.tsx"], bundle: true, format: "esm", outdir: "dist/assets", minify: !watch, sourcemap: true,
  target: ["es2020"], jsx: "automatic", define: { "process.env.NODE_ENV": watch ? '"development"' : '"production"' },
  logLevel: "info",
};
if (watch) { const ctx = await esbuild.context(opts); await ctx.watch(); } else { await esbuild.build(opts); }
