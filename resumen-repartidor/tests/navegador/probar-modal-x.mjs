// (2-dic-2026) la ✕ del modal de Publicidad se ve y cierra en un iPhone, aun con el modal scrolleado.
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { readFileSync, existsSync, statSync } from "node:fs";
import { join, extname, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { homedir } from "node:os";
const require = createRequire(import.meta.url);
function pw() {
  const c = ["playwright-core", "playwright", join(homedir(), "SaSS/DIXDY/clientes/destaperapido/node_modules/playwright-core")];
  try { for (const d of require("node:fs").readdirSync(join(homedir(), ".npm/_npx"))) c.push(join(homedir(), ".npm/_npx", d, "node_modules/playwright-core")); } catch {}
  for (const p of c) { try { return require(p); } catch {} }
  process.exit(2);
}
const { chromium, devices } = pw();
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const server = createServer((req, res) => {
  const u = new URL(req.url, "http://x");
  const f = join(REPO, u.pathname.replace(/^\/resumen-repartidor\//, ""));
  if (!existsSync(f) || !statSync(f).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { "Content-Type": extname(f) === ".png" ? "image/png" : "text/html; charset=utf-8" }); res.end(readFileSync(f));
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const b = await chromium.launch(existsSync(CHROME) ? { executablePath: CHROME } : {});
const ctx = await b.newContext({ ...devices["iPhone 13"] });
const p = await ctx.newPage();
await p.goto(`http://127.0.0.1:${server.address().port}/resumen-repartidor/listado.html?repartidor=p-9t4kqv`);
await p.waitForTimeout(5000);
const abre = p.locator('[class*="pub"]').filter({ hasText: /\$/ }).first();
await abre.click({ timeout: 5000 }).catch(() => {});
await p.waitForTimeout(800);
let n = await p.locator(".modal .modal-x").count();
console.log("modal abierto:", n);
if (n) {
  await p.evaluate(() => { document.querySelector(".modal").scrollTop = 1500; });
  await p.waitForTimeout(300);
  await p.screenshot({ path: process.argv[2] });
  const box = await p.locator(".modal .modal-x").boundingBox();
  console.log("x visible en", JSON.stringify(box));
  await p.locator(".modal .modal-x").tap();
  await p.waitForTimeout(300);
  console.log("tras tocar ✕, modales:", await p.locator(".modal-bg").count());
}
await b.close(); server.close();
