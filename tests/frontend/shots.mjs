// Capturas rápidas para revisar el diseño mientras se trabaja (no es una prueba).
// Uso: con el servidor de tests/frontend/server.py arrancado, `node shots.mjs [carpeta] [filtro]`.
import chromium from "@sparticuz/chromium";
import { mkdirSync } from "node:fs";
import { chromium as playwright } from "playwright-core";

const BASE = `http://127.0.0.1:${process.env.NEXARO_E2E_PORT ?? "8765"}`;
const OUT = process.argv[2] ?? "/tmp/shots";
const FILTER = process.argv[3] ?? "";
mkdirSync(OUT, { recursive: true });
const executablePath = await chromium.executablePath();
const args = chromium.args.filter((a) => !/disable-web-security|disable-site-isolation|IsolateOrigins/.test(a));

const ROUTES = ["chat", "agents", "models", "documents", "admin", "security", "dashboard", "developer", "finance", "organizations", "prompts", "settings", "experiences", "files", "projects", "writing", "capabilities", "code", "learning", "factory", "career", "datalab"];
const VIEWS = [
  ["d-light", "light", { width: 1440, height: 900 }],
  ["d-dark", "dark", { width: 1440, height: 900 }],
  ["t-light", "light", { width: 820, height: 1100 }],
  ["m-light", "light", { width: 390, height: 844 }],
];
const errors = [];
for (const [tag, scheme, viewport] of VIEWS) {
  if (FILTER && !FILTER.split(",").some((f) => tag.startsWith(f))) continue;
  const browser = await playwright.launch({ executablePath, args, headless: true });
  // FULL=1: ventana alta para ver la página entera (el desplazamiento está en .page-body, no en el documento).
  const context = await browser.newContext({ colorScheme: scheme, viewport: process.env.FULL === "1" ? { ...viewport, height: 2200 } : viewport, baseURL: BASE });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(`${tag}: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && !/401|415/.test(m.text())) errors.push(`${tag}: ${m.text()}`); });
  await page.goto("/");
  await page.fill("#email", "admin@x.io");
  await page.fill("#password", "correct-horse-battery");
  await page.click("button[type=submit]");
  await page.waitForSelector(".app");
  // Conversación con código (el modelo falso responde con un bloque para «dame codigo»).
  await page.goto("/#/chat");
  await page.getByRole("button", { name: "Escribir código" }).click();
  await page.fill("#message", "dame codigo");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .code .tok-num");
  await page.waitForSelector(".message-footer");
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/${tag}-chat-thread.png` });
  await page.keyboard.press("Control+k");
  await page.waitForSelector(".palette[open]");
  await page.keyboard.type("ad");
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/${tag}-palette.png` });
  await page.keyboard.press("Escape");
  const routes = tag.startsWith("d-light") || process.env.ALL === "1" ? ROUTES : ["chat", "agents", "models", "admin", "documents", "dashboard"];
  for (const route of routes) {
    await page.goto(`/#/${route}`);
    await page.waitForTimeout(450);
    await page.screenshot({ path: `${OUT}/${tag}-${route}.png` });
  }
  await browser.close();
}
console.log(errors.length ? errors.join("\n") : "sin errores de consola");
