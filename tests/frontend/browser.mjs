// Comprobación en Chromium REAL (no jsdom): carga de módulos, CSP, fuente, temas, errores de consola
// y capturas de referencia para docs/design/screenshots. Opcional: necesita `npm install` (≈70 MB).
import chromium from "@sparticuz/chromium";
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium as playwright } from "playwright-core";
import { totp } from "./totp.mjs";

const BASE = `http://127.0.0.1:${process.env.NEXARO_E2E_PORT ?? "8765"}`;
const OUT = new URL("../../docs/design/screenshots/", import.meta.url).pathname;
mkdirSync(OUT, { recursive: true });
const executablePath = await chromium.executablePath();
// El paquete desactiva la seguridad web (pensado para AWS Lambda): aquí se quita para probar lo real.
const args = chromium.args.filter((a) => !/disable-web-security|disable-site-isolation|IsolateOrigins/.test(a));
const problems = [];

async function scenario(name, { scheme, viewport }, run) {
  // --single-process: un navegador por escenario.
  const browser = await playwright.launch({ executablePath, args, headless: true });
  const context = await browser.newContext({ colorScheme: scheme, viewport, baseURL: BASE });
  const page = await context.newPage();
  page.on("pageerror", (error) => problems.push(`${name}: ${error.message}`));
  page.on("console", (message) => {
    const text = message.text();
    // /api/auth/me sin sesión (401) y el adjunto no admitido que se prueba a propósito (415).
    const expected401 = /401 \(Unauthorized\)|415 \(Unsupported Media Type\)/.test(text);
    if (["error", "warning"].includes(message.type()) && !expected401) problems.push(`${name}: ${text}`);
  });
  try {
    await run(page);
  } finally {
    await browser.close();
  }
  console.log("ok -", name);
}

// El administrador tiene MFA obligatorio (ADR-0056). Da de alta su TOTP la primera vez; después
// cada escenario reutiliza esa sesión completa (un código TOTP solo vale una vez por paso de 30 s).
// `fresh` obliga a entrar por el formulario con un código de recuperación (tras cerrar sesión).
const ADMIN = "studio@x.io";
let adminCookies = null;
let recoveryCodes = [];

async function login(page, email, { fresh = false } = {}) {
  const account = email === "admin@x.io" ? ADMIN : email;
  if (account === ADMIN && adminCookies && !fresh) {
    await page.context().addCookies(adminCookies);
    await page.goto("/");
    await page.waitForSelector(".app");
    return;
  }
  await page.goto("/");
  await page.fill("#email", account);
  await page.fill("#password", "correct-horse-battery");
  await page.click("button[type=submit]");
  await page.waitForSelector(".app, #totp-secret, #mfa-code");
  if (await page.locator("#totp-secret").count()) {
    const secret = await page.locator("#totp-secret").textContent();
    await page.fill("#totp-code", totp(secret));
    await page.getByRole("button", { name: "Activar" }).click();
    await page.waitForSelector(".recovery-codes-list li");
    recoveryCodes = await page.locator(".recovery-codes-list code").allTextContents();
    await page.check("#codes-saved");
    await page.getByRole("button", { name: "Continuar" }).click();
  } else if (await page.locator("#mfa-code").count()) {
    await page.getByRole("button", { name: "Usar un código de recuperación" }).click();
    await page.fill("#mfa-code", recoveryCodes.shift());
    await page.getByRole("button", { name: "Verificar" }).click();
  }
  await page.waitForSelector(".app");
  if (account === ADMIN && !fresh) adminCookies = await page.context().cookies();
}

// Un menú desplegable debe verse entero: Playwright hace clic aunque el elemento esté dentro de
// un panel de 10 px con barra de desplazamiento, así que se comprueba la geometría real.
async function assertMenuVisible(page, selector, label) {
  const panel = page.locator(`${selector}:not([hidden])`);
  await panel.waitFor();
  const { height, scroll, client } = await panel.evaluate((el) => ({ height: el.getBoundingClientRect().height, scroll: el.scrollHeight, client: el.clientHeight }));
  assert.ok(height >= 40 && scroll <= client + 1, `${label}: el menú se ve entero (alto ${height}px, contenido ${scroll}px)`);
  const item = panel.getByRole("button", { name: label });
  const box = await item.boundingBox();
  const hit = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.textContent ?? "", [box.x + box.width / 2, box.y + box.height / 2]);
  assert.ok(hit.includes(label), `${label}: el botón es el que recibe el clic (encontrado «${hit}»)`);
}

const shots = [
  ["d-light", "light", { width: 1280, height: 800 }],
  ["d-dark", "dark", { width: 1280, height: 800 }],
  ["m-light", "light", { width: 390, height: 780 }],
];
for (const [tag, scheme, viewport] of shots) {
  await scenario(`flujo ${tag}`, { scheme, viewport }, async (page) => {
    await page.goto("/");
    await page.waitForSelector("form.auth-card");
    assert.equal(await page.evaluate(async () => { await document.fonts.ready; return document.fonts.check("14px Inter"); }), true, "Inter no cargó");
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    assert.equal(bg, scheme === "dark" ? "rgb(28, 29, 27)" : "rgb(251, 250, 248)");
    await page.screenshot({ path: `${OUT}${tag}-login.png` });

    await login(page, "admin@x.io");
    const studioSheet = await page.evaluate(async () => { const response = await fetch("/css/studio.css"); return { status: response.status, text: await response.text() }; });
    assert.equal(studioSheet.status, 200, "la hoja NEXARO Studio debe servirse desde el frontend");
    assert.match(studioSheet.text, /NEXARO STUDIO/, "la hoja de estilos debe ser la del nuevo diseño");
    // La barra lateral sigue el tema: gris muy claro en claro, carbón en oscuro.
    assert.equal(await page.locator(".sidebar").evaluate((el) => getComputedStyle(el).backgroundColor), scheme === "dark" ? "rgb(23, 24, 22)" : "rgb(244, 243, 239)");
    await page.fill("#message", "Hola, ¿qué puedes hacer?");
    await page.press("#message", "Enter");
    await page.waitForSelector(".message.assistant:not(:has-text('Pensando'))");
    assert.equal(await page.locator(".message b").count(), 0, "el HTML del modelo debe verse como texto");
    await page.screenshot({ path: `${OUT}${tag}-chat.png` });

    await page.goto("/#/control");
    await page.waitForSelector(".service-tile");
    await page.screenshot({ path: `${OUT}${tag}-control.png` });
  });
}

await scenario("menú de usuario, perfil y tema", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "user@x.io");
  const trigger = page.getByRole("button", { name: /Menú de usuario/ });
  await trigger.click();
  assert.equal(await trigger.getAttribute("aria-expanded"), "true");
  await page.keyboard.press("Escape");
  assert.equal(await trigger.getAttribute("aria-expanded"), "false");
  assert.equal(await page.evaluate(() => document.activeElement?.className), "user-trigger", "Escape debe devolver el foco al botón");
  await trigger.click();
  await page.getByRole("link", { name: "Ajustes" }).click();
  await page.waitForSelector("fieldset.choices");
  await page.getByLabel("Oscuro").check();
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");
  assert.equal(await page.evaluate(() => getComputedStyle(document.body).backgroundColor), "rgb(28, 29, 27)");
  await page.reload();
  await page.waitForSelector(".app");
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark", "el tema no persistió");
});

await scenario("tabla y confirmación en administración", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/control/usuarios");
  await page.waitForSelector("table");
  await page.getByLabel("Buscar", { exact: true }).fill("pend");
  assert.equal(await page.locator("tbody tr").count(), 1);
  await page.getByRole("button", { name: "Correo" }).click();
  assert.equal(await page.locator("th[aria-sort]").getAttribute("aria-sort"), "ascending");
  await page.getByRole("button", { name: "Rechazar" }).click();
  await page.waitForSelector("dialog[open]");
  assert.equal(await page.evaluate(() => document.activeElement?.textContent), "Cancelar", "el foco inicial es la opción segura");
  await page.keyboard.press("Escape");
  await page.waitForSelector("dialog", { state: "detached" });
  assert.ok((await page.locator("tbody tr").first().textContent()).includes("Pendiente"), "cancelar no debe cambiar nada");
  await page.screenshot({ path: `${OUT}d-light-admin-table.png` });
});

await scenario("administración: instalar un modelo con progreso", { scheme: "light", viewport: { width: 1280, height: 860 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/control/ia");
  await page.getByRole("tab", { name: "Modelos" }).click();
  await page.getByLabel("Modelo de la biblioteca de Ollama").fill("gemma3:1b");
  await page.locator(".model-install").getByRole("button", { name: "Instalar", exact: true }).click();
  await page.locator("dialog[open]").getByRole("button", { name: "Instalar" }).click();
  await page.waitForSelector(".model-install progress:not([hidden])");
  await page.screenshot({ path: `${OUT}d-light-admin-models.png` });
  await page.getByRole("button", { name: "Desinstalar gemma3:1b" }).waitFor();
  await page.getByRole("button", { name: "Desinstalar gemma3:1b" }).click();
  await page.locator("dialog[open]").getByRole("button", { name: "Desinstalar" }).click();
  await page.getByRole("button", { name: "Desinstalar gemma3:1b" }).waitFor({ state: "detached" });
  // Registro de modelos (APEX A3): legible y sin desbordar la página.
  const registry = page.locator("table", { has: page.locator("caption", { hasText: "Registro de modelos" }) });
  await registry.scrollIntoViewIfNeeded();
  await registry.screenshot({ path: `${OUT}d-light-admin-registry.png` });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, `el registro no desborda la página (${overflow}px)`);
});

await scenario("writing: redacción natural con cambios marcados", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/writing");
  await page.locator(".writing-new").click();
  await page.locator("#writing-text").fill("Cabe destacar que este hito histórico sumó 1.200 usuarios. En definitiva, el futuro es prometedor.");
  await page.locator(".nw > summary").click();
  await page.getByRole("button", { name: "Mejorar redacción natural" }).click();
  await page.locator(".nw-tabs").getByRole("button", { name: "Cambios" }).click();
  await page.waitForSelector(".nw-diff ins");
  await page.screenshot({ path: `${OUT}d-light-writing-natural.png` });
  await page.locator(".writing-tools").getByRole("button", { name: "Eliminar" }).click();
  await page.locator("dialog[open]").getByRole("button", { name: "Eliminar" }).click();
  await page.waitForSelector(".writing-pane .empty-state");
});

await scenario("panel y campana de avisos (escritorio)", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/dashboard");
  await page.waitForSelector(".stats");
  await page.getByRole("button", { name: /^Avisos/ }).click();
  await page.waitForSelector("#notifications-panel:not([hidden])");
  assert.ok((await page.locator(".notice").count()) >= 1, "el admin con una solicitud pendiente debe ver un aviso real");
  await page.screenshot({ path: `${OUT}d-light-dashboard.png` });
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#notifications-panel").isHidden(), true);
});

await scenario("panel sin desbordamiento horizontal (móvil)", { scheme: "dark", viewport: { width: 390, height: 780 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/dashboard");
  await page.waitForSelector(".stats");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert.ok(overflow <= 0, `desbordamiento horizontal: ${overflow}px`);
  const header = await page.locator(".page-intro").boundingBox();
  const dashboard = await page.locator(".dashboard-grid").boundingBox();
  assert.ok(header && dashboard && header.y + header.height <= dashboard.y + 1, "el encabezado no debe solaparse con el panel");
  await page.screenshot({ path: `${OUT}m-dark-dashboard.png` });
});

await scenario("documentos: subida, pregunta con fuentes", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  const status = await page.evaluate(async () => (await fetch("/api/organizations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Demo Docs", slug: "demo-docs" }) })).status);
  assert.equal(status, 201);
  await page.goto("/#/documents");
  await page.waitForSelector("#doc-file");
  await page.setInputFiles("#doc-file", { name: "politica-vacaciones.txt", mimeType: "text/plain", buffer: Buffer.from("Las vacaciones son de 22 días laborables al año.\n\nSe solicitan con quince días de antelación.") });
  await page.getByRole("button", { name: "Subir" }).click();
  await page.waitForSelector(".data-table");
  await page.getByLabel("Pregunta o búsqueda").fill("vacaciones antelación");
  await page.getByRole("button", { name: "Preguntar" }).click();
  await page.waitForSelector(".sources");
  await page.screenshot({ path: `${OUT}d-light-documents.png`, fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert.ok(overflow <= 0);
});

await scenario("finanzas: gastos, resumen y gráfico", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  const hoy = new Date();
  const mes = (atras) => { const d = new Date(hoy.getFullYear(), hoy.getMonth() - atras, 1, 12); return d.toISOString().slice(0, 10); };
  await page.evaluate(async (fechas) => {
    const created = await fetch("/api/organizations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Demo Fin", slug: "demo-fin" }) });
    const org = (await created.json()).id;
    const gastos = [[fechas[0], "Hosting", "software", 1210, 210], [fechas[0], "Tren a cliente", "viajes", 4560, 0], [fechas[1], "Licencias", "software", 9900, 1718], [fechas[2], "Publicidad", "marketing", 15000, 2603]];
    for (const [spent_on, description, category, amount_cents, vat_cents] of gastos)
      await fetch(`/api/organizations/${org}/expenses`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ spent_on, description, category, amount_cents, vat_cents }) });
  }, [mes(0), mes(1), mes(3)]);
  await page.goto("/#/finance");
  await page.waitForSelector("#fin-org");
  await page.selectOption("#fin-org", { label: "Demo Fin" });
  await page.waitForSelector(".data-table");
  await page.waitForSelector(".chart-figure");
  await page.screenshot({ path: `${OUT}d-light-finance.png`, fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert.ok(overflow <= 0);
});

await scenario("developer: clave creada con secreto visible una vez", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  const status = await page.evaluate(async () => (await fetch("/api/organizations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Demo Dev", slug: "demo-dev" }) })).status);
  assert.equal(status, 201);
  await page.goto("/#/developer");
  await page.getByLabel("Nombre de la clave").fill("Producción");
  await page.getByRole("button", { name: "Crear clave" }).click();
  await page.waitForSelector(".secret-card");
  assert.match(await page.locator(".secret-card input").inputValue(), /^nxr_/);
  // La captura no debe contener una cadena con forma de clave real, aunque sea de una base de pruebas.
  await page.locator(".secret-card input").evaluate((el) => { el.value = "nxr_EJEMPLO-no-es-una-clave"; });
  await page.screenshot({ path: `${OUT}d-light-developer.png` });
  await page.goto("/#/dashboard");
  await page.goto("/#/developer");
  await page.waitForSelector(".data-table");
  assert.equal(await page.locator(".secret-card").count(), 0, "el secreto no debe volver a mostrarse");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert.ok(overflow <= 0);
});

await scenario("seguridad: resumen y sin desbordamiento (escritorio y móvil)", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  for (let i = 0; i < 3; i++) {
    await page.evaluate(() => fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: "intruso@x.io", password: "clave-incorrecta-123" }) }));
  }
  await page.goto("/#/security"); // redirige al Control Center, sección Seguridad
  await page.waitForSelector(".chart");
  assert.equal(await page.evaluate(() => location.hash), "#/control/seguridad");
  await page.screenshot({ path: `${OUT}d-light-security.png` });
  await page.setViewportSize({ width: 390, height: 780 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert.ok(overflow <= 0, `desbordamiento horizontal: ${overflow}px`);
});

// NEXARO Control Center (ADR-0052): capturas de cada sección en escritorio (claro y oscuro) y en
// móvil, sin desbordamiento horizontal ni errores de consola.
const CONTROL_SECTIONS = [["resumen", ".service-tile"], ["rendimiento", ".line-chart"], ["logs", ".log-message"], ["alertas", ".control-panel .card"], ["infraestructura", ".data-table"], ["sistema", ".control-panel .data-table"], ["backups", ".stats"], ["seguridad", ".chart, .stats"]];
for (const [tag, scheme, viewport] of [["d-light", "light", { width: 1366, height: 900 }], ["d-dark", "dark", { width: 1366, height: 900 }], ["m-light", "light", { width: 390, height: 844 }]]) {
  await scenario(`control center ${tag}`, { scheme, viewport }, async (page) => {
    await login(page, "admin@x.io");
    // Muestras reales del monitor (cada 2 s en el servidor de pruebas) para que las series se vean.
    await page.waitForTimeout(5000);
    for (const [section, ready] of CONTROL_SECTIONS) {
      await page.goto(`/#/control/${section}`);
      await page.waitForSelector(`.control-nav a[aria-current="page"][href="#/control/${section}"]`);
      await page.waitForSelector(ready);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `${section}: desbordamiento horizontal ${overflow}px`);
      if (["resumen", "rendimiento", "logs"].includes(section) || tag === "d-light") await page.screenshot({ path: `${OUT}${tag}-control-${section}.png`, fullPage: tag !== "m-light" });
    }
    // El texto visible no usa el punto medio (regla de estilo del proyecto).
    assert.ok(!(await page.evaluate(() => document.body.innerText.includes("\u00b7"))), "sin punto medio en la interfaz");
  });
}

await scenario("cajón de navegación en móvil", { scheme: "light", viewport: { width: 390, height: 780 } }, async (page) => {
  await login(page, "user@x.io");
  assert.equal(await page.locator("#sidebar").isVisible(), false, "la barra lateral empieza cerrada");
  const open = page.getByRole("button", { name: "Abrir navegación" });
  await open.click();
  await page.locator("#sidebar").waitFor({ state: "visible" }); // la transición dura 200 ms
  await page.waitForFunction(() => getComputedStyle(document.querySelector("#sidebar")).transform === "none");
  await page.screenshot({ path: `${OUT}m-light-drawer.png` });
  await page.keyboard.press("Escape");
  await page.locator("#sidebar").waitFor({ state: "hidden" });
  await open.click();
  await page.locator("#sidebar").waitFor({ state: "visible" });
  await page.getByRole("button", { name: /Menú de usuario/ }).click();
  await page.getByRole("link", { name: "Organizaciones" }).click();
  await page.waitForSelector("#page-title:has-text('Organizaciones')");
  await page.locator("#sidebar").waitFor({ state: "hidden" }); // navegar cierra el cajón
});

await scenario("navegación por teclado", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "user@x.io");
  await page.goto("/#/organizations"); // sin autoenfoque (el chat enfoca su cuadro de texto al abrirse)
  await page.reload();
  await page.waitForSelector(".app");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement?.className), "skip-link");
  await page.keyboard.press("Enter");
  assert.equal(await page.evaluate(() => document.activeElement?.id), "view", "el enlace de salto debe mover el foco al contenido");
});

await scenario("modelos: lista real del proveedor y rutas del gateway (admin)", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("button", { name: /Menú de usuario/ }).click();
  await page.getByRole("link", { name: "Modelos" }).click();
  await page.waitForSelector("#page-title:has-text('Modelos')");
  await page.waitForSelector(".models-grid table");
  const names = await page.locator(".models-grid tbody td:first-child .mono").allTextContents();
  assert.ok(names.includes("qwen2.5:3b"), `el modelo del proveedor debe aparecer: ${names}`);
  assert.equal(await page.locator(".model-default").count(), 1, "se marca el modelo predeterminado");
  // Las rutas del gateway ya no se duplican aquí: el admin tiene el enlace al Control Center.
  assert.equal(await page.locator("a[href='#/control/ia']").count(), 1);
  // NEXARO Router (ADR-0049): declarado frente a medido y estado de cada modelo.
  const routerTable = page.locator("table", { has: page.locator("caption", { hasText: "Modelos para el router" }) });
  assert.ok((await routerTable.locator("tbody tr").count()) >= 2, "el router lista los instalados");
  assert.equal(await page.locator("a[data-nav='models']").getAttribute("aria-current"), "page");
  await page.screenshot({ path: `${OUT}d-light-models.png`, fullPage: true });
});

await scenario("barra lateral contraída: solo iconos, se recuerda y se puede expandir", { scheme: "dark", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/dashboard");
  await page.waitForSelector(".stats");
  await page.getByRole("button", { name: "Contraer barra lateral" }).click();
  // La columna se anima (0,2 s): se espera al ancho final en lugar de medir a mitad.
  await page.waitForFunction(() => document.querySelector("#sidebar").getBoundingClientRect().width <= 72, null, { timeout: 2000 });
  assert.equal(await page.locator(".nav-label").first().isVisible(), false, "las etiquetas se ocultan");
  assert.equal(await page.locator("a[data-nav='agents']").getAttribute("title"), "Agentes", "cada icono conserva su nombre");
  await page.reload();
  await page.waitForSelector(".app");
  assert.equal(await page.evaluate(() => document.querySelector(".app").dataset.sidebar), "collapsed", "la preferencia persiste");
  await page.screenshot({ path: `${OUT}d-dark-collapsed.png` });
  await page.getByRole("button", { name: "Expandir barra lateral" }).click();
  await page.locator(".nav-label").first().waitFor({ state: "visible", timeout: 2000 });
  assert.equal(await page.evaluate(() => localStorage.getItem("nexaro_sidebar")), "expanded", "expandir también se recuerda");
});

await scenario("chat: copiar mensaje al portapapeles y Ajustes desde el menú", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
  // admin: user@x.io debe llegar sin conversaciones al E2E de jsdom, que comparte la base de datos.
  await login(page, "admin@x.io");
  await page.goto("/#/chat");
  await page.fill("#message", "texto para copiar");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .message-copy");
  await page.locator(".message.assistant .message-copy").last().click();
  await page.waitForSelector(".message.assistant .message-copy:has-text('Copiado')");
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(copied, "Hola <b>mundo</b> desde el modelo falso", "se copia el texto original, no el HTML pintado");
  await page.getByRole("button", { name: /Menú de usuario/ }).click();
  await page.getByRole("link", { name: "Ajustes" }).click();
  await page.waitForSelector("fieldset.choices");
  assert.equal(await page.evaluate(() => location.hash), "#/settings");
});

await scenario("administración: las pestañas son visibles", { scheme: "light", viewport: { width: 1366, height: 768 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/control/ia");
  await page.waitForSelector("table");
  const tabs = await page.locator("[role=tab]").evaluateAll((els) => els.map((el) => el.getBoundingClientRect().height));
  assert.ok(tabs.length >= 3 && tabs.every((height) => height >= 32), `pestañas aplastadas: ${tabs}`);
});

await scenario("pantalla inicial: saludo, composer centrado y sugerencias que desaparecen", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("button", { name: "Nueva conversación" }).first().click();
  await page.waitForSelector(".chat-main.is-empty .welcome");
  assert.equal(await page.locator(".suggestion").count(), 4);
  const welcome = await page.locator(".welcome").boundingBox();
  const composer = await page.locator(".composer").boundingBox();
  assert.ok(composer.y > welcome.y && composer.y < 900 * 0.75, "el composer va justo debajo del saludo, no pegado abajo");
  await page.screenshot({ path: `${OUT}d-light-chat-empty.png` });
  // «Escribir código» elige el agente de desarrollo real.
  await page.getByRole("button", { name: "Escribir código" }).click();
  assert.equal(await page.locator(".agent-trigger .chip-label").textContent(), "Desarrollador de software");
  await page.fill("#message", "dame codigo");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .code .tok-num");
  assert.equal(await page.locator(".suggestion").first().isVisible(), false, "las sugerencias desaparecen al conversar");
  assert.equal(await page.locator(".code-block").getAttribute("data-lang"), "py");
  await page.screenshot({ path: `${OUT}d-light-chat-code.png` });
});

await scenario("selector de modelo: lista real agrupada y cambio sin salir de la conversación", { scheme: "dark", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("button", { name: "Modelo", exact: true }).click();
  await page.waitForSelector(".model-picker:not([hidden])");
  const names = await page.locator(".model-picker .picker-name").allTextContents();
  assert.deepEqual(names, ["Automático", "Según la tarea", "qwen2.5:3b", "llama3.2:latest"], "solo los modelos que devuelve el proveedor, más el router (ADR-0032)");
  assert.match(await page.locator(".model-picker .picker-group").textContent(), /^Local, fake$/);
  await page.screenshot({ path: `${OUT}d-dark-model-picker.png` });
  // NEXARO Router (ADR-0049): con «Según la tarea» aparecen las preferencias por temática.
  assert.equal(await page.locator(".router-box").isVisible(), false, "sin router no hay preferencias");
  await page.locator(".model-picker .picker-option", { hasText: "Según la tarea" }).click();
  await page.waitForSelector(".model-picker", { state: "hidden" });
  await page.getByRole("button", { name: "Modelo", exact: true }).click();
  await page.locator(".router-box summary").click();
  assert.equal(await page.locator(".router-prefs select").count(), 8, "una preferencia por temática");
  await page.screenshot({ path: `${OUT}d-dark-router-prefs.png` });
  await page.locator(".model-picker .picker-option", { hasText: "llama3.2:latest" }).click();
  await page.waitForSelector(".model-picker", { state: "hidden" });
  assert.equal(await page.locator(".model-trigger .chip-label").textContent(), "llama3.2:latest");
});

await scenario("historial: búsqueda y grupos por fecha en la barra lateral", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.waitForSelector(".history-item");
  assert.equal(await page.locator(".history-heading").first().textContent(), "Hoy");
  const before = await page.locator(".history-item").count();
  await page.fill("#history-search", "texto para copiar");
  await page.waitForFunction((n) => document.querySelectorAll(".history-item").length < n, before);
  assert.ok((await page.locator(".history-item").count()) >= 1);
  await page.fill("#history-search", "zzz-sin-resultados");
  await page.waitForSelector("text=Ninguna conversación coincide.");
});

await scenario("adjuntar: subir, progreso, errores, quitar, arrastrar y elegir de Archivos; el mensaje conserva sus adjuntos", { scheme: "light", viewport: { width: 1280, height: 800 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("button", { name: "Nueva conversación" }).first().click();
  await page.waitForSelector(".welcome");
  await page.getByRole("button", { name: "Adjuntar y herramientas" }).click();
  await page.waitForSelector(".tools-picker:not([hidden])");
  assert.match(await page.locator(".tools-picker").textContent(), /Se guardan en Archivos/, "se dice dónde se guarda");

  // Selector de archivos: dos válidos y uno no admitido (error claro, recuperable).
  await page.setInputFiles("#chat-attach", [
    { name: "nota-adjunta.txt", mimeType: "text/plain", buffer: Buffer.from("El código de acceso del almacén es la palabra girasol.") },
    { name: "inventario.csv", mimeType: "text/csv", buffer: Buffer.from("pieza;stock\nfiltro;12\n") },
    { name: "programa.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ\x90\x00") },
  ]);
  await page.waitForSelector(".composer-file.is-ready:has-text('nota-adjunta.txt')");
  await page.waitForSelector(".composer-file.is-ready:has-text('inventario.csv')");
  await page.waitForSelector(".composer-file.is-error:has-text('Tipo de archivo no admitido')");
  await page.fill("#message", "¿Qué dice la nota?");
  await page.press("#message", "Enter");
  await page.waitForSelector(".toast:has-text('Hay adjuntos con error')");
  assert.equal(await page.locator(".message.user").count(), 0, "no se envía con un adjunto roto sin decidir");
  await page.getByRole("button", { name: "Quitar programa.exe" }).click();
  await page.getByRole("button", { name: "Quitar inventario.csv" }).click();
  assert.equal(await page.locator(".composer-file").count(), 1, "quitar antes de enviar");

  // Arrastrar y soltar sobre el composer.
  const drop = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["mes;horas\noctubre;160\n"], "horas.csv", { type: "text/csv" }));
    return data;
  });
  await page.dispatchEvent(".composer", "dragover", { dataTransfer: drop });
  await page.dispatchEvent(".composer", "drop", { dataTransfer: drop });
  await page.waitForSelector(".composer-file.is-ready:has-text('horas.csv')");
  await page.screenshot({ path: `${OUT}d-light-chat-attach.png` });

  let body = null;
  page.on("request", (request) => { if (request.url().endsWith("/api/chat/stream")) body = JSON.parse(request.postData()); });
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .message-copy");
  assert.equal(body.file_ids.length, 2, "el mensaje lleva referencias, no contenido");
  await page.locator(".message.user .message-file a", { hasText: "nota-adjunta.txt" }).waitFor();
  assert.equal(await page.locator(".composer-file").count(), 0, "la bandeja se vacía al enviar");

  // La conversación conserva sus adjuntos al volver a abrirla.
  const conversation = await page.evaluate(() => decodeURIComponent(location.hash.split("/")[2]));
  await page.reload();
  await page.goto(`/#/chat/${encodeURIComponent(conversation)}`);
  await page.locator(".message.user .message-file a", { hasText: "horas.csv" }).waitFor();
  const download = page.waitForEvent("download");
  await page.locator(".message.user .message-file a", { hasText: "nota-adjunta.txt" }).click();
  assert.equal((await download).suggestedFilename(), "nota-adjunta.txt");

  // Reutilizar un archivo de Archivos sin volver a subirlo.
  const before = await page.evaluate(async () => (await (await fetch("/api/files")).json()).usage.files);
  await page.getByRole("button", { name: "Adjuntar y herramientas" }).click();
  await page.getByRole("button", { name: "Elegir de Archivos" }).click();
  await page.waitForSelector(".file-picker:not([hidden]) .menu-item");
  await page.fill("#chat-file-search", "inventario");
  await page.locator(".file-picker .menu-item", { hasText: "inventario.csv" }).click();
  await page.waitForSelector(".composer-file.is-ready:has-text('inventario.csv')");
  await page.fill("#message", "Resume el inventario");
  await page.press("#message", "Enter");
  await page.locator(".message.user .message-file a", { hasText: "inventario.csv" }).waitFor();
  const after = await page.evaluate(async () => (await (await fetch("/api/files")).json()).usage.files);
  assert.equal(after, before, "elegir de Archivos no duplica el archivo");
});

await scenario("proyectos: crear, conversar dentro con su contexto visible y mover conversaciones", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("link", { name: "Proyectos" }).click();
  await page.waitForSelector("#page-title:has-text('Proyectos')");
  await page.getByRole("button", { name: "Nuevo proyecto" }).click();
  await page.fill("#project-name", "Tesis de máster");
  await page.fill("#project-description", "Investigación sobre redes locales");
  await page.fill("#project-instructions", "Cita las fuentes en formato APA.");
  await page.selectOption("#project-agent", "research");
  await page.getByRole("button", { name: "Crear proyecto" }).click();
  await page.waitForSelector("#page-title:has-text('Tesis de máster')");
  await page.screenshot({ path: `${OUT}d-light-project.png` });

  // Nueva conversación dentro: agente del proyecto preseleccionado y project_id en el primer mensaje.
  let sent = null;
  page.on("request", (request) => { if (request.url().endsWith("/api/chat/stream")) sent = JSON.parse(request.postData()); });
  await page.getByRole("button", { name: "Nueva conversación" }).last().click();
  await page.waitForSelector("#page-title:has-text('Nueva conversación en Tesis de máster')");
  assert.equal(await page.locator(".agent-trigger .chip-label").textContent(), "Asistente de investigación");
  assert.equal(await page.locator(".context-trigger .chip-label").textContent(), "Tesis de máster");
  await page.fill("#message", "Hola, ¿qué puedes hacer?");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .message-copy");
  assert.ok(sent?.project_id, "el primer mensaje lleva el proyecto");
  assert.equal(sent.agent, "research");
  const projectId = sent.project_id; // `sent` cambia con cada mensaje posterior
  await page.getByRole("button", { name: "Contexto de la conversación" }).click();
  await page.waitForSelector(".context-panel:not([hidden])");
  const context = await page.locator(".context-panel").textContent();
  assert.match(context, /Tesis de máster/);
  assert.match(context, /Con sus instrucciones/);
  assert.match(context, /No se consultan/, "los documentos no se activan solos");
  await page.screenshot({ path: `${OUT}d-light-chat-context.png` });
  await page.keyboard.press("Escape");

  // La página del proyecto lista la conversación.
  await page.goto(`/#/projects/${encodeURIComponent(projectId)}`);
  await page.waitForSelector(".project-page .recent-list li");

  // Mover otra conversación al proyecto desde el menú del chat.
  await page.getByRole("button", { name: "Nueva conversación" }).first().click();
  await page.waitForSelector(".welcome");
  await page.fill("#message", "otra pregunta");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .message-copy");
  await page.getByRole("button", { name: "Opciones de la conversación" }).click();
  await page.getByRole("button", { name: "Mover a «Tesis de máster»" }).click();
  await page.waitForSelector(".context-trigger.has-project");
  await page.goto(`/#/projects/${encodeURIComponent(projectId)}`);
  await page.waitForFunction(() => document.querySelectorAll(".project-page .recent-list li").length === 2);
});

for (const viewport of [{ width: 1440, height: 900 }, { width: 1366, height: 768 }, { width: 390, height: 844 }]) {
  await scenario(`cuenta: el menú muestra «Cerrar sesión» y cierra la sesión (${viewport.width}px)`, { scheme: "light", viewport }, async (page) => {
    await login(page, "admin@x.io", { fresh: true }); // sesión propia: cerrarla no afecta a las demás
    if (viewport.width < 900) await page.getByRole("button", { name: "Abrir navegación" }).click();
    await page.locator(".user-trigger").click();
    await assertMenuVisible(page, ".account-menu", "Cerrar sesión");
    if (viewport.width === 1366) await page.screenshot({ path: `${OUT}d-light-account-menu.png`, clip: { x: 0, y: 380, width: 420, height: 388 } });
    await page.getByRole("button", { name: "Cerrar sesión" }).click();
    await page.waitForSelector("form.auth-card");
    await page.reload();
    await page.waitForSelector("form.auth-card"); // la sesión no vuelve al recargar
  });
}

await scenario("experiencias: buscar, fijar en la barra lateral y ocultar", { scheme: "dark", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.getByRole("link", { name: "Experiencias" }).click();
  await page.waitForSelector(".launcher-grid");
  await page.screenshot({ path: `${OUT}d-dark-experiences.png` });
  await page.fill("#experience-search", "gastos");
  await page.waitForFunction(() => document.querySelectorAll(".launcher-item").length === 1);
  assert.equal(await page.locator(".launcher-copy strong").textContent(), "Finanzas");
  await page.getByRole("button", { name: "Fijar en la barra lateral: Finanzas" }).click();
  await page.locator(".nav-pinned a[data-nav='finance']").waitFor();
  await page.fill("#experience-search", "");
  await page.getByRole("button", { name: "Ocultar: Actividad" }).click();
  assert.equal(await page.locator(".launcher-copy strong", { hasText: "Actividad" }).count(), 0, "las ocultas salen de la lista");
  await page.getByRole("button", { name: /Ver ocultas/ }).click();
  await page.getByRole("button", { name: "Mostrar: Actividad" }).click();
  await page.reload();
  await page.waitForSelector(".nav-pinned a[data-nav='finance']"); // se recuerda
});

await scenario("writing: documento con propuesta del asistente, versiones y exportación", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/writing");
  await page.getByRole("button", { name: "Nuevo documento" }).first().click();
  await page.waitForSelector("#writing-text");
  await page.fill("#writing-title", "Propuesta para Talleres Ruiz");
  await page.selectOption("#writing-kind", "proposal");
  await page.fill("#writing-text", "## Objetivo\n\nDigitalizar las citas del taller.\n\n## Alcance\n\nReserva en línea y recordatorios por correo.");
  await page.keyboard.press("Control+s");
  await page.waitForSelector(".writing-status:text-is('Guardado')");
  await page.locator(".writing-link", { hasText: "Propuesta para Talleres Ruiz" }).waitFor();
  await page.getByRole("button", { name: "Resumir" }).click();
  await page.waitForSelector(".proposal-actions");
  assert.equal(await page.locator(".proposal b").count(), 0, "la propuesta es texto");
  await page.getByRole("button", { name: "Comparar" }).click();
  await page.screenshot({ path: `${OUT}d-light-writing.png` });
  await page.getByRole("button", { name: "Descartar" }).click();
  assert.match(await page.inputValue("#writing-text"), /Digitalizar las citas/, "descartar no toca el texto");
  await page.getByRole("button", { name: "Vista previa" }).click();
  await page.waitForSelector(".writing-preview .md-heading");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar" }).click();
  await assertMenuVisible(page, ".popover.menu", "Markdown (.md)");
  await page.getByRole("button", { name: "Markdown (.md)" }).click();
  assert.equal((await download).suggestedFilename(), "Propuesta para Talleres Ruiz.md");
  await page.getByRole("button", { name: "Versiones" }).click();
  await page.waitForSelector(".versions-menu .menu-item");
  await page.keyboard.press("Escape");
});

await scenario("fábrica: encargo, requisitos y desglose propuestos, presupuesto y propuesta", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/factory");
  await page.getByRole("button", { name: "Nuevo encargo" }).click();
  await page.fill("#factory-client", "Clínica Dental Sur");
  await page.fill("#factory-title", "Reservas online");
  await page.fill("#factory-brief", "Quieren que sus pacientes pidan cita desde la web y reciban un recordatorio.");
  await page.getByRole("button", { name: "Crear encargo" }).click();
  await page.waitForSelector(".factory-sheet");
  const requirements = page.locator(".factory-section", { has: page.locator("h2", { hasText: "Requisitos" }) });
  await requirements.getByRole("button", { name: "Proponer con IA" }).click();
  await requirements.locator(".factory-suggestion-list li").nth(2).waitFor();
  assert.equal(await page.locator(".factory-suggestion-list b").count(), 0, "lo que propone el modelo es texto");
  await requirements.getByRole("button", { name: "Añadir seleccionados" }).click();
  await page.getByRole("button", { name: "Guardar requisitos" }).click();
  const work = page.locator(".factory-section", { has: page.locator("h2", { hasText: "Desglose del trabajo" }) });
  await work.getByRole("button", { name: "Proponer con IA" }).click();
  await work.locator(".factory-suggestion-list li").nth(1).waitFor();
  await work.getByRole("button", { name: "Añadir seleccionados" }).click();
  await page.getByRole("button", { name: "Guardar desglose" }).click();
  await page.fill("#factory-rate", "45");
  await page.getByRole("button", { name: "Recalcular" }).click();
  await page.locator(".factory-budget-table").waitFor();
  await page.setViewportSize({ width: 1440, height: 1500 }); // el panel tiene su propio scroll
  await page.locator(".factory-sheet").evaluate((el) => el.scrollIntoView({ block: "start" }));
  await page.screenshot({ path: `${OUT}d-light-factory.png` });
  await page.getByRole("button", { name: "Crear o actualizar propuesta" }).click();
  await page.getByRole("link", { name: "Abrir la propuesta en Writing" }).click();
  await page.waitForSelector("#writing-text");
  assert.match(await page.inputValue("#writing-text"), /# Propuesta: Reservas online/);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goBack();
  await page.waitForSelector(".factory-sheet");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, `la fábrica no desborda en móvil (${overflow}px)`);
});

await scenario("ecosistema: el proyecto reúne Writing y lo guardado pasa a Conocimiento", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  const projectId = await page.evaluate(async () => {
    const response = await fetch("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "NEXARO Antivirus", instructions: "Usa terminología MITRE ATT&CK." }) });
    return (await response.json()).id;
  });
  await page.goto(`/#/projects/${encodeURIComponent(projectId)}`);
  await page.getByRole("button", { name: "Nuevo documento" }).click();
  await page.waitForSelector("#writing-text");
  assert.equal(await page.locator("#writing-project option:checked").textContent(), "NEXARO Antivirus", "el documento nace en el proyecto");
  await page.fill("#writing-title", "Arquitectura del motor de firmas");
  await page.fill("#writing-text", "El motor compara hashes SHA-256 con la base de firmas firmada.");
  await page.keyboard.press("Control+s");
  await page.waitForSelector(".writing-status:text-is('Guardado')");

  let assist = null;
  page.on("request", (request) => { if (request.url().endsWith("/assist")) assist = request.url(); });
  await page.getByRole("button", { name: "Mejorar redacción" }).click();
  await page.waitForSelector(".proposal-actions");
  assert.ok(assist, "la asistencia sale desde el documento del proyecto");

  await page.getByRole("button", { name: "Guardar en Conocimiento" }).click();
  await page.locator(".knowledge-menu .menu-item", { hasText: "Demo Docs" }).click();
  await page.waitForSelector(".toast:has-text('Guardado en los documentos de Demo Docs')");

  await page.goto(`/#/projects/${encodeURIComponent(projectId)}`);
  await page.locator(".project-writing a", { hasText: "Arquitectura del motor de firmas" }).waitFor();
  await page.screenshot({ path: `${OUT}d-light-project-writing.png` });
  const titles = await page.evaluate(async () => {
    const { organizations } = await (await fetch("/api/organizations")).json();
    const org = organizations.find((o) => o.name === "Demo Docs");
    const { documents } = await (await fetch(`/api/organizations/${org.id}/documents`)).json();
    return documents.map((d) => d.title);
  });
  assert.ok(titles.includes("Arquitectura del motor de firmas"), "Conocimiento lo guarda como cualquier documento");
});

await scenario("archivos: almacenamiento común compartido por proyectos, Data Lab y Conocimiento", { scheme: "dark", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/files");
  await page.waitForSelector(".files-list");
  await page.setInputFiles("#files-input", [
    { name: "pedidos-taller.csv", mimeType: "text/csv", buffer: Buffer.from("fecha;cliente;importe\n2026-11-02;Ruiz;120,50\n2026-11-03;Gómez;80\n") },
    { name: "politica-garantias.md", mimeType: "text/markdown", buffer: Buffer.from("# Garantías\n\nLas reparaciones tienen tres meses de garantía.") },
  ]);
  await page.locator(".files-table .file-name", { hasText: "pedidos-taller.csv" }).waitFor();
  await page.locator(".files-table .file-name", { hasText: "politica-garantias.md" }).waitFor();

  await page.selectOption("select[aria-label='Proyecto de pedidos-taller.csv']", { label: "NEXARO Antivirus" });
  await page.waitForSelector(".toast:has-text('Archivo movido')");
  await page.getByRole("button", { name: "Añadir a Conocimiento: politica-garantias.md" }).click();
  await page.locator(".knowledge-menu:not([hidden]) .menu-item", { hasText: "Demo Docs" }).click();
  await page.waitForSelector(".toast:has-text('Añadido a los documentos de Demo Docs')");
  await page.screenshot({ path: `${OUT}d-dark-files.png` });

  await page.getByRole("button", { name: "Abrir en Data Lab: pedidos-taller.csv" }).click();
  await page.waitForSelector(".datalab-table");
  assert.match(await page.locator(".datalab-head").textContent(), /2 filas, 3 columnas/);

  const projectId = await page.evaluate(async () => (await (await fetch("/api/projects")).json()).projects.find((p) => p.name === "NEXARO Antivirus").id);
  await page.goto(`/#/projects/${encodeURIComponent(projectId)}`);
  await page.locator(".project-files a", { hasText: "pedidos-taller.csv" }).waitFor();
  const download = page.waitForEvent("download");
  await page.locator(".project-files a", { hasText: "pedidos-taller.csv" }).click();
  assert.equal((await download).suggestedFilename(), "pedidos-taller.csv");
});

await scenario("data lab: CSV en el navegador, gráfico y pregunta con el resumen visible", { scheme: "dark", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/datalab");
  await page.waitForSelector(".datalab-drop");
  const rows = ["fecha;cliente;servicio;importe"];
  const services = ["Revisión", "Cambio de aceite", "Neumáticos", "Frenos"];
  for (let i = 0; i < 120; i++) rows.push(`2026-${String(1 + (i % 11)).padStart(2, "0")}-${String(1 + (i % 27)).padStart(2, "0")};Cliente ${1 + (i % 37)};${services[i % 4]};${(40 + ((i * 37) % 260)).toString().replace(".", ",")},50`);
  const uploads = [];
  page.on("request", (request) => { if (request.method() !== "GET") uploads.push(request.url()); });
  await page.setInputFiles("#datalab-file", { name: "taller.csv", mimeType: "text/csv", buffer: Buffer.from(rows.join("\n")) });
  await page.waitForSelector(".datalab-table");
  assert.deepEqual(uploads, [], "el archivo no sale del navegador");
  assert.match(await page.locator(".datalab-head").textContent(), /120 filas, 4 columnas/);
  await page.selectOption("#datalab-chart-column", { label: "importe" });
  await page.waitForSelector(".chart-figure");
  await page.fill("#datalab-question", "¿Qué servicio factura más de media?");
  await page.getByRole("button", { name: "Revisar y enviar" }).click();
  await page.waitForSelector(".datalab-payload");
  await page.screenshot({ path: `${OUT}d-dark-datalab.png` });
  const shown = JSON.parse(await page.locator(".datalab-payload").textContent());
  assert.equal(shown.sample.length, 10, "solo 10 filas de muestra");
  let body = null;
  page.on("request", (request) => { if (request.url().endsWith("/api/datalab/analyze")) body = JSON.parse(request.postData()); });
  await page.getByRole("button", { name: "Enviar", exact: true }).click();
  await page.waitForSelector(".datalab-answer .md");
  assert.deepEqual(body.summary, shown);
});

// NEXARO Studio 2.0: búsqueda global, catálogo de agentes y metadatos de ejecución en claro/oscuro.
await scenario("paleta de comandos: Ctrl+K, teclado y navegación real", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.keyboard.press("Control+k");
  await page.waitForSelector(".palette[open]");
  assert.equal(await page.evaluate(() => document.activeElement?.classList.contains("palette-input")), true, "el foco va al buscador");
  await page.keyboard.type("logs");
  assert.equal(await page.locator(".palette-option[aria-selected='true'] .palette-name").textContent(), "Logs");
  await page.screenshot({ path: `${OUT}d-light-palette.png` });
  await page.keyboard.press("Enter");
  await page.waitForSelector(".control-nav-link[aria-current='page']:has-text('Logs')");
  assert.equal(await page.locator(".palette[open]").count(), 0, "se cierra al elegir");
  await page.getByRole("button", { name: "Buscar módulos, conversaciones y acciones" }).first().click();
  await page.waitForSelector(".palette[open]");
  await page.keyboard.press("Escape");
  await page.waitForSelector(".palette[open]", { state: "detached", timeout: 2000 }).catch(() => {});
  assert.equal(await page.locator(".palette[open]").count(), 0, "Escape cierra");
});

// Con ui@x.io: el límite de mensajes al modelo es por usuario y por minuto
// (CHAT_REQUESTS_PER_MINUTE) y el E2E espera historiales vacíos en sus propias cuentas.
await scenario("agentes: catálogo con iconos, permisos y uso directo en el chat", { scheme: "light", viewport: { width: 1440, height: 900 } }, async (page) => {
  await login(page, "ui@x.io");
  await page.goto("/#/agents");
  await page.waitForSelector(".agent-card .agent-use");
  await page.screenshot({ path: `${OUT}d-light-agents.png` });
  await page.getByRole("button", { name: "Usar Desarrollador de software en el chat" }).click();
  await page.waitForSelector(".chat-main.is-empty");
  await page.waitForSelector(".agent-trigger .chip-label:has-text('Desarrollador de software')", { timeout: 3000 });
  await page.fill("#message", "dame codigo");
  await page.press("#message", "Enter");
  await page.waitForSelector(".message.assistant .message-meta");
  assert.equal(await page.locator(".message.assistant .message-agent").textContent(), "Desarrollador de software");
  assert.match(await page.locator(".message.assistant .message-meta").textContent(), /qwen2\.5:3b/);
});

for (const [tag, scheme, viewport] of [["d-dark", "dark", { width: 1440, height: 900 }], ["m-dark", "dark", { width: 390, height: 844 }]]) {
  await scenario(`conversación con código y metadatos (${tag})`, { scheme, viewport }, async (page) => {
    await login(page, "ui@x.io");
    await page.goto("/#/chat");
    await page.getByRole("button", { name: "Escribir código" }).click();
    await page.fill("#message", "dame codigo");
    await page.press("#message", "Enter");
    await page.waitForSelector(".message.assistant .message-footer");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 0, `${tag}: desbordamiento horizontal de ${overflow}px`);
    await page.screenshot({ path: `${OUT}${tag}-chat-code.png` });
  });
}

await scenario("módulos en móvil: las tablas son fichas sin desplazamiento horizontal", { scheme: "light", viewport: { width: 390, height: 844 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/control/usuarios");
  await page.waitForSelector("#admin-panel .data-table tbody tr");
  const layout = await page.evaluate(() => {
    const table = document.querySelector("#admin-panel .data-table");
    const cell = table.querySelector("tbody td");
    return { display: getComputedStyle(cell).display, label: getComputedStyle(cell, "::before").content, scroll: table.querySelector(".table-wrap").scrollWidth - table.querySelector(".table-wrap").clientWidth };
  });
  assert.equal(layout.display, "block", "cada celda es una línea de la ficha");
  assert.equal(layout.label, '"Correo"', "la celda muestra el nombre de su columna");
  assert.ok(layout.scroll <= 0, `sin desplazamiento horizontal en la tabla (${layout.scroll}px)`);
  await page.screenshot({ path: `${OUT}m-light-admin-table.png` });
});

await scenario("ajustes y finanzas: sin huecos de rejilla ni botones ocultos a la vista", { scheme: "light", viewport: { width: 1440, height: 1400 } }, async (page) => {
  await login(page, "admin@x.io");
  await page.goto("/#/settings");
  await page.waitForSelector(".profile-page > .card");
  const gap = await page.evaluate(() => {
    const intro = document.querySelector(".profile-page > .page-intro").getBoundingClientRect();
    const card = document.querySelector(".profile-page > .card").getBoundingClientRect();
    return card.top - intro.bottom;
  });
  assert.ok(gap < 60, `la primera tarjeta va justo debajo del encabezado (hueco de ${gap}px)`);
  await page.goto("/#/finance");
  await page.waitForSelector("#fin-month");
  assert.equal(await page.getByRole("button", { name: "Cancelar edición" }).isVisible(), false, "[hidden] oculta aunque el botón fije su display");
});

// Matriz de resoluciones del encargo: sin desbordamiento horizontal y con navegación accesible.
const VIEWPORTS = [[1920, 1080], [1440, 900], [1366, 768], [768, 1024], [390, 844], [360, 800]];
await scenario("resoluciones: panel, chat, modelos y Control Center sin desbordamiento", { scheme: "dark", viewport: { width: 1920, height: 1080 } }, async (page) => {
  await login(page, "admin@x.io");
  for (const [width, height] of VIEWPORTS) {
    await page.setViewportSize({ width, height });
    await page.reload(); // el marco decide su estado inicial (barra contraída en tablet) al cargarse
    await page.waitForSelector(".app");
    if (width === 768) assert.equal(await page.evaluate(() => document.querySelector(".app").dataset.sidebar), "collapsed", "en tablet la barra empieza contraída");
    for (const [route, title, ready] of [["dashboard", "Panel", ".stats"], ["chat", null, ".composer"], ["models", "Modelos", ".models-grid"], ["control", "Control Center", ".service-tile"], ["writing", "Writing", ".writing-list .writing-new"], ["datalab", "Data Lab", ".datalab-drop"], ["files", "Archivos", ".files-list"], ["learning", "Learning Hub", "#learning-status"]]) {
      await page.goto(`/#/${route}`);
      if (title) await page.waitForSelector(`#page-title:has-text('${title}')`);
      await page.waitForSelector(ready);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 0, `${width}×${height} #/${route}: desbordamiento horizontal de ${overflow}px`);
      const mobile = width <= 760;
      assert.equal(await page.locator(".menu-button").isVisible(), mobile, `${width}px: botón de menú ${mobile ? "visible" : "oculto"}`);
      if (!mobile) assert.equal(await page.locator("#sidebar").isVisible(), true, `${width}px: barra lateral visible`);
      // Sin rasgos de plantilla: ni texto en mayúsculas por CSS ni metadatos unidos con «·».
      const template = await page.evaluate(() => {
        const visible = [...document.querySelectorAll("body *")].filter((el) => el.offsetParent && el.childElementCount === 0 && el.textContent.trim());
        return {
          uppercase: visible.filter((el) => getComputedStyle(el).textTransform === "uppercase").map((el) => el.textContent.trim()).slice(0, 5),
          middots: visible.filter((el) => / · /.test(el.textContent)).map((el) => el.textContent.trim()).slice(0, 5),
        };
      });
      assert.deepEqual(template, { uppercase: [], middots: [] }, `${width}px #/${route}: rasgos de plantilla`);
      const small = await page.locator(".composer .button, .page-intro .button").evaluateAll((els) => els.filter((el) => el.offsetParent && el.getBoundingClientRect().height < 40).length);
      assert.equal(small, 0, `${width}px #/${route}: botones principales demasiado pequeños`);
    }
    if (width === 768) await page.screenshot({ path: `${OUT}t-dark-control-768.png` });
    if (width === 1440) {
      await page.goto("/#/learning");
      await page.waitForSelector("#learning-status");
      await page.screenshot({ path: `${OUT}d-dark-learning.png` });
    }
    if (width === 360) {
      await page.goto("/#/dashboard");
      await page.waitForSelector(".stats");
      await page.screenshot({ path: `${OUT}m-dark-dashboard-360.png`, fullPage: true });
    }
  }
});

assert.deepEqual(problems, [], `errores en el navegador:\n${problems.join("\n")}`);
console.log("\nNavegador real: todo OK");
process.exit(0);
