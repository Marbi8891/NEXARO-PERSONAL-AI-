// Accesibilidad en Chromium REAL con axe-core (WCAG 2.2 A/AA): todas las vistas, tema claro y
// oscuro, escritorio y móvil. Falla con cualquier violación «serious» o «critical»; las «moderate»
// y «minor» se listan como aviso. Uso: A11Y=1 tests/frontend/run.sh  (o node a11y.mjs con el
// servidor de pruebas en marcha). REPORT=1 escribe el detalle en a11y-report.json.
import chromium from "@sparticuz/chromium";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium as playwright } from "playwright-core";

const BASE = `http://127.0.0.1:${process.env.NEXARO_E2E_PORT ?? "8765"}`;
const AXE = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const TAGS = process.env.BEST_PRACTICE === "1" ? ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] : ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const BLOCKING = new Set(["serious", "critical"]);

const GUEST = ["/login", "/register"];
const USER = ["/dashboard", "/chat", "/agents", "/models", "/experiences", "/projects", "/writing", "/datalab", "/files", "/factory", "/career", "/career/profile", "/learning", "/documents", "/prompts", "/finance", "/developer", "/organizations", "/settings"];
const ADMIN = ["/admin", "/security"];

const executablePath = await chromium.executablePath();
const args = chromium.args.filter((a) => !/disable-web-security|disable-site-isolation|IsolateOrigins/.test(a));
const findings = [];

async function audit(page, label) {
  // Sin animaciones ni carga pendiente: lo que se evalúa es la vista estable.
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(150);
  // Por evaluate (CDP), no con <script>: la CSP de NEXARO bloquea, con razón, los scripts en línea.
  if (!(await page.evaluate(() => typeof window.axe !== "undefined"))) await page.evaluate(AXE);
  const result = await page.evaluate(async (tags) => {
    const r = await window.axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] });
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.slice(0, 5).map((n) => ({ target: n.target.join(" "), summary: n.failureSummary })) , count: v.nodes.length }));
  }, TAGS);
  for (const v of result) findings.push({ view: label, ...v });
}

async function run(name, { scheme, viewport }, email, paths) {
  const browser = await playwright.launch({ executablePath, args, headless: true });
  const context = await browser.newContext({ colorScheme: scheme, viewport, baseURL: BASE, reducedMotion: "reduce" });
  const page = await context.newPage();
  try {
    if (email) {
      await page.goto("/");
      await page.fill("#email", email);
      await page.fill("#password", "correct-horse-battery");
      await page.click("button[type=submit]");
      await page.waitForSelector(".app");
    }
    for (const path of paths) {
      await page.goto(`/#${path}`);
      await page.waitForSelector(email ? ".app main, .app" : "form");
      await audit(page, `${name} ${path}`);
    }
  } finally {
    await browser.close();
  }
}

const desktop = { width: 1280, height: 800 };
const mobile = { width: 390, height: 780 };
await run("claro", { scheme: "light", viewport: desktop }, null, GUEST);
await run("claro", { scheme: "light", viewport: desktop }, "user@x.io", USER);
await run("claro", { scheme: "light", viewport: desktop }, "admin@x.io", ADMIN);
await run("oscuro", { scheme: "dark", viewport: desktop }, "user@x.io", USER);
await run("móvil", { scheme: "light", viewport: mobile }, "user@x.io", ["/dashboard", "/chat", "/career", "/files"]);

// Resumen agrupado por regla: la misma causa suele repetirse en todas las vistas.
const byRule = new Map();
for (const f of findings) {
  const entry = byRule.get(f.id) ?? { impact: f.impact, help: f.help, views: new Set(), nodes: 0, example: f.nodes[0] };
  entry.views.add(f.view);
  entry.nodes += f.count;
  byRule.set(f.id, entry);
}
let blocking = 0;
for (const [id, e] of [...byRule].sort((a, b) => (BLOCKING.has(b[1].impact) ? 1 : 0) - (BLOCKING.has(a[1].impact) ? 1 : 0))) {
  if (BLOCKING.has(e.impact)) blocking += 1;
  console.log(`${BLOCKING.has(e.impact) ? "FALLO" : "aviso"} [${e.impact}] ${id}: ${e.help} — ${e.nodes} elementos en ${e.views.size} vistas (p. ej. ${[...e.views][0]}: ${e.example?.target})`);
}
if (process.env.REPORT === "1") writeFileSync(new URL("./a11y-report.json", import.meta.url), JSON.stringify(findings, null, 2));
const views = GUEST.length + USER.length * 2 + ADMIN.length + 4;
console.log(`${views} vistas auditadas; ${byRule.size} reglas con incidencias; ${blocking} graves o críticas`);
if (blocking) process.exit(1);
