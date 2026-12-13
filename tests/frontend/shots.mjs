// Capturas rápidas para revisar el diseño mientras se trabaja (no es una prueba).
// Uso: con el servidor de tests/frontend/server.py arrancado, `node shots.mjs [carpeta] [filtro]`.
import chromium from "@sparticuz/chromium";
import { mkdirSync } from "node:fs";
import { chromium as playwright } from "playwright-core";
import { totp } from "./totp.mjs";

const BASE = `http://127.0.0.1:${process.env.NEXARO_E2E_PORT ?? "8765"}`;
const OUT = process.argv[2] ?? "/tmp/shots";
const FILTER = process.argv[3] ?? "";
mkdirSync(OUT, { recursive: true });
const executablePath = await chromium.executablePath();
const args = chromium.args.filter((a) => !/disable-web-security|disable-site-isolation|IsolateOrigins/.test(a));

// Cuenta: ACCOUNT=admin@x.io (por defecto; los administradores dan de alta el TOTP en el primer
// acceso y se capturan esas pantallas) o cualquier otra cuenta sembrada en server.py.
const ACCOUNT = process.env.ACCOUNT ?? "admin@x.io";
let cookies = null;
async function login(page, tag) {
  if (cookies) {
    await page.context().addCookies(cookies);
    await page.goto("/");
    await page.waitForSelector(".app");
    return;
  }
  await page.goto("/");
  await page.fill("#email", ACCOUNT);
  await page.fill("#password", "correct-horse-battery");
  await page.click("button[type=submit]");
  await page.waitForSelector(".app, #totp-secret, #mfa-code");
  if (await page.locator("#totp-secret").count()) {
    await page.screenshot({ path: `${OUT}/${tag}-mfa-setup.png` });
    const secret = await page.locator("#totp-secret").textContent();
    await page.fill("#totp-code", totp(secret));
    await page.getByRole("button", { name: "Activar" }).click();
    await page.waitForSelector(".recovery-codes-list li");
    await page.screenshot({ path: `${OUT}/${tag}-recovery-codes.png` });
    await page.check("#codes-saved");
    await page.getByRole("button", { name: "Continuar" }).click();
  }
  await page.waitForSelector(".app");
  cookies = await page.context().cookies();
}

const ROUTES = ["settings/security", "control/resumen", "control/usuarios", "control/cuentas", "control/seguridad", "control/logs", "control/sistema", "chat", "agents", "models", "documents", "dashboard", "developer", "finance", "organizations", "prompts", "settings", "experiences", "files", "projects", "writing", "capabilities", "code", "learning", "factory", "career", "datalab"];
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
  await login(page, tag);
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
  const routes = tag.startsWith("d-light") || process.env.ALL === "1" ? ROUTES : ["chat", "agents", "models", "control/resumen", "control/usuarios", "settings/security", "documents", "dashboard"];
  for (const route of routes) {
    await page.goto(`/#/${route}`);
    await page.waitForTimeout(450);
    await page.screenshot({ path: `${OUT}/${tag}-${route.replace("/", "-")}.png` });
  }
  await browser.close();
}
// Pantallas sin sesión: acceso, recuperación y verificación del segundo factor.
for (const [tag, scheme, viewport] of [["d-light", "light", { width: 1280, height: 800 }], ["m-dark", "dark", { width: 390, height: 844 }]]) {
  const browser = await playwright.launch({ executablePath, args, headless: true });
  const page = await (await browser.newContext({ colorScheme: scheme, viewport, baseURL: BASE })).newPage();
  await page.goto("/#/forgot");
  await page.waitForSelector(".auth-card");
  await page.screenshot({ path: `${OUT}/${tag}-forgot.png` });
  if (ACCOUNT === "admin@x.io" && cookies) {
    await page.goto("/#/login");
    await page.fill("#email", ACCOUNT);
    await page.fill("#password", "correct-horse-battery");
    await page.click("button[type=submit]");
    await page.waitForSelector("#mfa-code");
    await page.screenshot({ path: `${OUT}/${tag}-mfa-verify.png` });
  }
  await browser.close();
}
console.log(errors.length ? errors.join("\n") : "sin errores de consola");
