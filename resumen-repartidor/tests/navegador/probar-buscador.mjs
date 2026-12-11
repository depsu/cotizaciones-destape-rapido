// Buscador de Entregas (11-dic-2026) en Chrome sin ventana, con 7 entregas INVENTADAS: Supabase se
// intercepta entero (lecturas con datos de mentira, escrituras anotadas), así que no toca la base ni
// muestra datos de clientes. Uso: node probar-buscador.mjs <listado.html generado> [carpeta-capturas]
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { readFileSync, existsSync, mkdtempSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join, dirname } from "node:path";
import { homedir, tmpdir } from "node:os";
const require = createRequire(import.meta.url);
function resolverPlaywright() {
  const cands = ["playwright-core", "playwright", join(homedir(), "SaSS/DIXDY/clientes/destaperapido/node_modules/playwright-core")];
  try { for (const d of require("node:fs").readdirSync(join(homedir(), ".npm/_npx"))) cands.push(join(homedir(), ".npm/_npx", d, "node_modules/playwright-core")); } catch { /* sin npx */ }
  for (const p of cands) { try { return require(p); } catch { /* siguiente */ } }
  console.error("✗ No encuentro playwright-core. Corre una vez: npx playwright@latest --version"); process.exit(2);
}
const { chromium } = resolverPlaywright();
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const [htmlRuta, capArg] = process.argv.slice(2);
if (!htmlRuta) { console.error("Uso: node probar-buscador.mjs <listado.html generado> [carpeta-capturas]"); process.exit(2); }
const tmp = mkdtempSync(join(tmpdir(), "buscador-"));
const capturas = capArg || tmp;
execFileSync("python3", [join(dirname(fileURLToPath(import.meta.url)), "datos-buscador.py"), join(tmp, "datos.json")], { stdio: "ignore" });
const HTML = readFileSync(htmlRuta);
const D = JSON.parse(readFileSync(join(tmp, "datos.json"), "utf8"));

const server = createServer((req, res) => {
  if (req.url.includes("/api/")) { res.writeHead(200, { "Content-Type": "application/json" }); res.end('{"ok":true,"eventos":[],"confirmadas":[]}'); return; }
  res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" }); res.end(HTML);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const BASE = `http://127.0.0.1:${server.address().port}/resumen-repartidor/listado.html?repartidor=p-9t4kqv`;
const browser = await chromium.launch(existsSync(CHROME) ? { executablePath: CHROME, headless: true } : { headless: true });
let malas = 0;
const ok = (c, msg, det) => { console.log((c ? "✅ " : "❌ ") + msg + (!c && det !== undefined ? "\n    → " + JSON.stringify(det).slice(0, 500) : "")); if (!c) malas++; };

const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "es-CL", timezoneId: "America/Santiago" });
const page = await ctx.newPage();
const errores = [], escrituras = [], pedidosCards = [];
page.on("pageerror", (e) => errores.push(String(e)));
await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, async (route) => {
  const r = route.request(), u = decodeURIComponent(r.url());
  if (!/supabase\.co/.test(u)) { await route.abort(); return; }
  const json = (b, st = 200) => route.fulfill({ status: st, headers: { "access-control-allow-origin": "*", "content-type": "application/json" }, body: JSON.stringify(b) });
  if (!["GET", "HEAD", "OPTIONS"].includes(r.method())) { escrituras.push(r.method() + " " + u.split("?")[0]); await json([], 201); return; }
  if (u.includes("/entrega_estado")) { await json(D.estado); return; }
  if (u.includes("/rest/v1/entrega?") && u.includes("card_html") && u.includes("id=in.(")) {
    const ids = [...u.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    pedidosCards.push(ids.join(","));
    await json(ids.map((id) => D.cards[id]).filter(Boolean)); return;
  }
  if (u.includes("/rest/v1/entrega?") && u.includes("eliminado=eq.false") && u.includes("data") && !u.includes("card_html")) { await json(D.rows); return; }
  await json([]);
});
await page.goto(BASE, { waitUntil: "domcontentloaded" });
await page.waitForFunction(() => document.body.classList.contains("listo"), null, { timeout: 30000 });
await page.waitForTimeout(1200);

const vistas = () => page.evaluate(() => [...document.querySelectorAll('.vista[data-vista="entregas"] .card-wrap[data-id]')]
  .filter((c) => !c.classList.contains("oculto-anterior") && !c.classList.contains("oculto-eliminado") && c.offsetParent !== null)
  .map((c) => c.getAttribute("data-id")).sort().join(","));
const enDom = () => page.evaluate(() => [...document.querySelectorAll('.card-wrap[data-id]')].map((c) => c.getAttribute("data-id")).sort().join(","));
const res = () => page.evaluate(() => { const p = document.getElementById("busca-res"); return p.hidden ? "" : p.textContent; });
const btnTxt = () => page.evaluate(() => document.getElementById("toggle-anteriores").textContent);
const secciones = () => page.evaluate(() => [...document.querySelectorAll('.vista[data-vista="entregas"] section')].filter((s) => s.offsetParent !== null).length);
async function escribir(q) { await page.fill("#busca-input", ""); await page.type("#busca-input", q, { delay: 15 }); await page.waitForTimeout(700); }
async function borrar() { await page.click("#busca-borrar"); await page.waitForTimeout(400); }

// ── estado de partida ──
const v0 = await vistas(), dom0 = await enDom(), b0 = await btnTxt(), s0 = await secciones();
ok(v0 === "t-901,t-902,t-903,t-904", "al abrir se ven las 4 pendientes", v0);
ok(b0.includes("(3)"), "botón Ver completadas (3)", b0);
const pend0 = await page.evaluate(() => document.getElementById("pend-count").textContent.trim());
ok(pend0 === "4", "la cabecera dice 4 pendientes", pend0);
const geo = await page.evaluate(() => {
  const b = document.getElementById("toggle-anteriores"), i = document.getElementById("busca-input"), x = document.getElementById("busca-borrar");
  const rb = b.getBoundingClientRect(), ri = i.getBoundingClientRect(), cs = getComputedStyle(i);
  return { debajo: ri.top >= rb.bottom - 1, alto: ri.height, letra: parseFloat(cs.fontSize), xHidden: x.hidden, ph: i.placeholder, ancho: ri.width,
    cabe: i.scrollWidth <= i.clientWidth };
});
ok(geo.debajo, "el buscador queda debajo de Ver completadas", geo);
ok(geo.alto >= 48 && geo.letra >= 17, "campo grande (alto y letra)", geo);
ok(geo.xHidden, "sin texto no se ve la ✕");
ok(geo.ph === "Busca por nombre, comuna, calle, teléfono o RUT", "texto de ayuda", geo.ph);
const ayuda = (w) => page.evaluate(() => {
  const i = document.getElementById("busca-input").getBoundingClientRect(), a = document.querySelector(".busca-ayuda");
  const r = a.getBoundingClientRect();
  return { visible: getComputedStyle(a).display !== "none", dentro: r.top >= i.top && r.bottom <= i.bottom && r.right <= i.right,
    completo: a.scrollWidth <= a.clientWidth + 1, texto: a.textContent, alto: Math.round(r.height), altoCampo: Math.round(i.height) };
});
let ay = await ayuda();
ok(ay.visible && ay.dentro && ay.completo && ay.texto === geo.ph, "la ayuda se lee entera dentro del campo (390px)", ay);
await page.setViewportSize({ width: 320, height: 700 }); await page.waitForTimeout(200);
ay = await ayuda();
ok(ay.visible && ay.dentro && ay.completo, "y también en un celular chico (320px)", ay);
await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(200);

// ── por nombre (una pendiente y una completada) ──
await escribir("jose");
ok(await vistas() === "t-901,t-907", "\"jose\" muestra la pendiente y la completada", await vistas());
ok(await res() === "2 resultados", "dice 2 resultados", await res());
ok(await page.evaluate(() => document.getElementById("pend-count").textContent.trim()) === "4", "buscar no cambia el conteo de la cabecera");
ok(await page.evaluate(() => !document.getElementById("busca-borrar").hidden), "con texto se ve la ✕");
ok(await page.evaluate(() => getComputedStyle(document.querySelector(".busca-ayuda")).display === "none"), "con texto se esconde la ayuda");
await page.screenshot({ path: join(capturas, "1-por-nombre.png") });
await escribir("JOSÉ ñúñez");
ok(await vistas() === "t-901", "dos palabras con tildes y mayúsculas", await vistas());

// ── por teléfono de una completada, de varias formas ──
for (const q of ["+56 9 1212 3434", "912123434", "9 1212 3434", "+56912123434"]) {
  await escribir(q);
  ok(await vistas() === "t-906", `teléfono "${q}"`, await vistas());
}
await escribir("9 1212 3434");
await page.screenshot({ path: join(capturas, "2-por-telefono.png") });
// ── por RUT, comuna y calle ──
for (const [q, esp] of [["76543210", "t-901"], ["76.543.210-k", "t-901"], ["77.111.222-3", "t-906"], ["penalolen", "t-901,t-905"],
  ["Peñalolén", "t-901,t-905"], ["maipu", "t-902"], ["los pinos 123", "t-904"], ["constructora", "t-901"], ["nunoa", "t-901"]]) {
  await escribir(q);
  ok(await vistas() === esp, `"${q}" → ${esp}`, await vistas());
}
await escribir("zzzz");
ok(await vistas() === "" && await res() === "No encontramos a nadie con eso", "sin resultados lo dice", await res());

// ── al borrar vuelve exactamente a como estaba ──
await borrar();
ok(await vistas() === v0, "con la ✕ vuelve la lista de antes", await vistas());
ok(await enDom() === dom0, "las completadas que trajo la búsqueda salen de la página", await enDom());
ok(await secciones() === s0 && await btnTxt() === b0 && await res() === "", "mismas secciones, mismo botón, sin letrero");
ok(await page.evaluate(() => !document.body.classList.contains("buscando") && document.getElementById("busca-borrar").hidden), "sin modo búsqueda y sin ✕");
await page.screenshot({ path: join(capturas, "3-borrado.png") });

// ── Escape también borra ──
await escribir("maipu"); await page.press("#busca-input", "Escape"); await page.waitForTimeout(300);
ok(await vistas() === v0 && await page.inputValue("#busca-input") === "", "Escape borra y vuelve");

// ── en Ver completadas ──
await page.click("#toggle-anteriores"); await page.waitForTimeout(900);
const vc = await vistas();
ok(vc === "t-905,t-906,t-907", "Ver completadas muestra las 3", vc);
await escribir("jose");
ok(await vistas() === "t-901,t-907", "buscando en completadas también salen las pendientes que calzan", await vistas());
await borrar();
ok(await vistas() === vc && (await btnTxt()).includes("Volver"), "al borrar sigue en Ver completadas, igual que antes", await vistas());
await page.click("#toggle-anteriores"); await page.waitForTimeout(700);
ok(await vistas() === v0, "volver a pendientes queda como al abrir", await vistas());

// ── cambiar de modo con una búsqueda escrita ──
await escribir("jose");
await page.click("#toggle-anteriores"); await page.waitForTimeout(900);
ok(await vistas() === "t-901,t-907", "con búsqueda, pasar a completadas mantiene los resultados", await vistas());
await page.click("#toggle-anteriores"); await page.waitForTimeout(900);
ok(await vistas() === "t-901,t-907", "y volver también (la completada vuelve a traerse)", await vistas());
await borrar();
ok(await vistas() === v0 && await enDom() === dom0, "borrar deja todo como al abrir");

// ── marcar entregado y cobrado mientras se busca ──
await escribir("maria");
await page.click('.card-wrap[data-id="t-902"] .est-btn.est-entregado'); await page.waitForTimeout(400);
await page.click('.card-wrap[data-id="t-902"] .est-btn.est-cobrado'); await page.waitForTimeout(2600);
ok(await vistas() === "t-902" && await res() === "1 resultado", "al cobrar buscando, la tarjeta sigue a la vista", { v: await vistas(), r: await res() });
ok(escrituras.length >= 2, "se guardó el cambio (escrituras interceptadas)", escrituras);
await borrar();
ok(await vistas() === "t-901,t-903,t-904", "al borrar, la recién cobrada ya no está entre las pendientes", await vistas());
ok((await btnTxt()).includes("(4)"), "Ver completadas sube a (4)", await btnTxt());
const pend = await page.evaluate(() => document.getElementById("pend-count").textContent.trim());
ok(pend === "3", "la cabecera baja a 3 pendientes", pend);

ok(errores.length === 0, "sin errores de JS en la página", errores);
await browser.close(); server.close();
console.log(malas ? `\n❌ ${malas} mal` : "\n✅ todo verde");
console.log("capturas en " + capturas);
process.exit(malas ? 1 : 0);
