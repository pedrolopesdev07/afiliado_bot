// No test dependencies: exercise the actual DOM and popup in an isolated headless browser.
// Fixtures resemble supported layouts; they do not establish compatibility with every live ML page.
import assert from "node:assert/strict";
import { readFile, mkdtemp, access } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)), "mercado-livre");
const choices = [process.env.CHROME_PATH, "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].filter(Boolean);
let executable;
for (const choice of choices) { try { await access(choice); executable = choice; break; } catch {} }
assert.ok(executable, "Set CHROME_PATH to a Chromium browser executable.");
const profile = await mkdtemp(join(tmpdir(), "ofertabot-extension-test-"));
const browser = spawn(executable, ["--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"], { windowsHide: true, stdio: "ignore" });
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
let ws;
const server = createServer(async (req, res) => {
  const filename = new URL(req.url, "http://localhost").pathname.slice(1) || "popup.html";
  if (!["popup.html", "popup.css", "popup.js", "collector.js", "aliexpress-collector.js", "csv.js"].includes(filename)) { res.writeHead(404).end(); return; }
  res.setHeader("Content-Type", filename.endsWith("js") ? "text/javascript" : filename.endsWith("css") ? "text/css" : "text/html");
  res.end(await readFile(join(root, filename)));
});
try {
  let port;
  for (let attempt = 0; attempt < 100; attempt++) {
    try { port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; break; } catch { await delay(100); }
  }
  assert.ok(port, "Browser did not start debugging.");
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json();
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, reject) => { ws.onopen = r; ws.onerror = reject; });
  let counter = 0;
  const pending = new Map();
  ws.onclose = ({ code, reason }) => {
    for (const task of pending.values()) task.reject(new Error(`CDP closed: ${code} ${reason}`));
    pending.clear();
  };
  ws.onmessage = ({ data }) => {
    const response = JSON.parse(data);
    const task = pending.get(response.id);
    if (task) { pending.delete(response.id); response.error ? task.reject(new Error(JSON.stringify(response.error))) : task.resolve(response.result); }
  };
  function command(method, params = {}) {
    const id = ++counter;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); }, 10000);
      pending.set(id, { resolve: (value) => { clearTimeout(timer); resolve(value); }, reject: (error) => { clearTimeout(timer); reject(error); } });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const result = await command("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    assert.ok(!result.exceptionDetails, JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }
  const source = (await readFile(join(root, "collector.js"), "utf8")).replace("export function", "function");
  await command("Page.enable");
  await command("Network.enable");
  await command("Network.setBlockedURLs", { urls: ["*mlstatic.com*", "*mercadolivre.com.br*"] });
  const fixture = `<main>
    <div class="poly-card"><a class="poly-component__title" href="https://produto.mercadolivre.com.br/MLB-123-fone-_JM?tracking=1">Fone sem fio</a><a href="https://produto.mercadolivre.com.br/MLB-123-fone-_JM#image">imagem</a>
      <s class="andes-money-amount"><span class="andes-money-amount__fraction">2.000</span></s>
      <div class="poly-price__current"><span class="andes-money-amount"><span class="andes-money-amount__fraction">1.234</span><span class="andes-money-amount__cents">56</span></span></div>
      <img class="poly-component__picture" data-src="https://http2.mlstatic.com/a.jpg">
      <span class="ui-search-installments"><span class="andes-money-amount__fraction">99</span></span></div>
    <div class="ui-search-result"><a href="https://www.mercadolivre.com.br/fone/p/MLB500?tracking=x"><h2 class="ui-search-item__title">Catálogo</h2></a></div>
    <div class="poly-card"><a href="https://www.mercadolivre.com.br/p/MLB600?wid=MLB700&tracking=x">Vendedor do catálogo</a></div>
    <div hidden><a href="https://produto.mercadolivre.com.br/MLB-900-invisivel">invisível</a></div>
    <a href="https://evil.test/MLB-999">Fora do ML</a><a href="https://lista.mercadolivre.com.br/fones">Categoria</a>
  </main>`;
  const tree = await command("Page.getFrameTree");
  await command("Page.setDocumentContent", { frameId: tree.frameTree.frame.id, html: fixture });
  const products = await evaluate(`(() => { const location = new URL("https://lista.mercadolivre.com.br/fones"); ${source}; return collectProducts(); })()`);
  assert.equal(products.items.length, 3);
  assert.equal(products.items[0].price, "1234.56");
  assert.equal(products.items[0].image_url, "https://http2.mlstatic.com/a.jpg");
  assert.equal(products.items[1].product_url, "https://www.mercadolivre.com.br/p/MLB500");
  assert.equal(products.items[1].price, null);
  assert.equal(products.items[2].product_url, "https://www.mercadolivre.com.br/p/MLB600?wid=MLB700");
  assert.ok(!products.items[0].product_url.includes("tracking"));
  const blocked = await evaluate(`(() => { const location = new URL("https://example.com"); ${source}; try { collectProducts(); return false; } catch { return true; } })()`);
  assert.equal(blocked, true);
  console.log("PASS: DOM capture, price scoping, hidden links, deduplication, catalog identities, domain guard");

  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const many = { source_url: products.source_url, items: Array.from({ length: 35 }, (_, i) => ({ ...products.items[0], title: `Produto ${i}`, product_url: `https://produto.mercadolivre.com.br/MLB-${1000 + i}-produto` })) };
  await command("Page.addScriptToEvaluateOnNewDocument", { source: `
    window.testState = { stored: {}, created: [], copied: "", capture: ${JSON.stringify(many)} };
    window.chrome = {
      storage: { local: { get: async () => testState.stored, set: async (data) => Object.assign(testState.stored, data) } },
      tabs: { query: async () => [{ id: 1 }], create: async (data) => testState.created.push(data) },
      scripting: { executeScript: async () => [{ result: testState.capture }] },
    };
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => { testState.copied = text; } } });
  ` });
  await command("Page.navigate", { url: `${base}/popup.html` });
  async function until(expression) {
    for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await delay(50); }
    throw new Error(`Timed out: ${expression}`);
  }
  await until(`document.getElementById("system-url")?.value === "http://localhost:3000"`);
  await evaluate(`document.getElementById("capture").click()`);
  await until(`document.querySelectorAll(".product").length === 35 && !document.getElementById("capture").disabled`);
  assert.equal(await evaluate(`document.querySelectorAll("input[type=checkbox]:checked").length`), 30);
  await evaluate(`document.querySelectorAll("input[type=checkbox]")[30].click()`);
  assert.equal(await evaluate(`document.querySelectorAll("input[type=checkbox]:checked").length`), 30);
  await evaluate(`document.getElementById("copy").click()`);
  await until(`testState.copied.split("\\n").length === 30`);
  await evaluate(`document.getElementById("send").click()`);
  await until(`testState.created.length === 1`);
  const opened = new URL(await evaluate(`testState.created[0].url`));
  const transferred = JSON.parse(decodeURIComponent(opened.hash.slice(1)));
  assert.equal(opened.pathname, "/mercado-livre/capturas");
  assert.equal(transferred.items.length, 30);
  assert.equal(transferred.items[0].title, "Produto 0");
  assert.equal(await evaluate(`testState.stored.draft.items.length`), 35);
  console.log("PASS: popup selection limit, persisted capture, clipboard order, transfer to system");

  const aliSource = (await readFile(join(root, "aliexpress-collector.js"), "utf8")).replace("export function", "function");
  const csvSource = (await readFile(join(root, "csv.js"), "utf8")).replace("export function", "function");
  const aliCapture = { source_url: "https://pt.aliexpress.com/w/fones.html", items: Array.from({length: 160}, (_, i) => ({title: `Ali ${i}`, product_url: `https://www.aliexpress.com/item/${1000 + i}.html`, price: null, image_url: ""})) };
  await evaluate(`testState.capture = ${JSON.stringify(aliCapture)}; document.getElementById("capture").click()`);
  await until(`document.querySelectorAll(".product").length === 160 && !document.getElementById("capture").disabled`);
  assert.equal(await evaluate(`document.querySelectorAll("input[type=checkbox]:checked").length`), 150);
  await evaluate(`document.querySelectorAll("input[type=checkbox]")[150].click()`);
  assert.equal(await evaluate(`document.querySelectorAll("input[type=checkbox]:checked").length`), 150);
  assert.equal(await evaluate(`document.getElementById("csv").hidden`), false);
  await evaluate(`window.exportedBlob = null; URL.createObjectURL = blob => { window.exportedBlob = blob; return "blob:test"; }; HTMLAnchorElement.prototype.click = function() {}; document.getElementById("csv").click()`);
  await until(`window.exportedBlob !== null && !document.getElementById("capture").disabled`);
  const csv = await evaluate(`window.exportedBlob.text()`);
  assert.equal(csv.trim().split("\r\n").length, 150);
  assert.ok(csv.includes('"https://www.aliexpress.com/item/1000.html"'));
  await evaluate(`document.getElementById("send").click()`);
  await until(`testState.created.length === 2`);
  const aliTransfer = new URL(await evaluate(`testState.created[1].url`));
  assert.equal(aliTransfer.pathname, "/aliexpress/capturas");
  assert.equal(JSON.parse(decodeURIComponent(aliTransfer.hash.slice(1))).items.length, 150);
  await evaluate(`document.getElementById("next").click()`);
  await until(`document.querySelectorAll("input[type=checkbox]:checked").length === 10 && !document.getElementById("capture").disabled`);
  await evaluate(`document.getElementById("csv").click()`);
  await until(`!document.getElementById("capture").disabled`);
  const nextCsv = await evaluate(`window.exportedBlob.text()`);
  assert.equal(nextCsv.trim().split("\r\n").length, 10);
  assert.ok(nextCsv.includes("/item/1150.html"));
  await evaluate(`testState.capture = ${JSON.stringify(many)}; document.getElementById("capture").click()`);
  await until(`document.querySelectorAll(".product").length === 35 && !document.getElementById("capture").disabled`);
  assert.equal(await evaluate(`testState.stored.savedDrafts.aliexpress.draft.items.length`), 160);
  assert.equal(await evaluate(`document.querySelectorAll("input[type=checkbox]:checked").length`), 30);
  console.log("PASS: AliExpress 150-row CSV download, selection cap, transfer, separate marketplace drafts");

  const aliFixture = `<main><a href="https://pt.aliexpress.com/item/10001.html?spm=x"><h3>Fone</h3><img alt="Fone" data-src="https://ae01.alicdn.com/a.jpg"><div class="price--current">R$ 123,45</div></a>
  <a href="https://www.aliexpress.com/item/10001.html">Repetido</a>
  <a href="https://aliexpress.com/item/10002.html"><h3>Outro</h3><div class="price--current">US $9.99</div></a>
  <a href="https://aliexpress.com.evil.test/item/999.html">Falso</a>
  <div hidden><a href="https://aliexpress.com/item/10003.html">Oculto</a></div></main>`;
  await command("Page.setDocumentContent", {frameId: tree.frameTree.frame.id, html: aliFixture});
  const aliProducts = await evaluate(`(() => {const location = new URL("https://pt.aliexpress.com/w/fones.html"); ${aliSource}; return collectAliExpressProducts();})()`);
  assert.equal(aliProducts.items.length, 2);
  assert.equal(aliProducts.items[0].product_url, "https://www.aliexpress.com/item/10001.html");
  assert.equal(aliProducts.items[0].price, "123.45");
  assert.equal(aliProducts.items[1].price, null);
  assert.equal(await evaluate(`(() => {${csvSource}; try {linksCsv(Array(151).fill("https://aliexpress.com/item/1.html")); return false;} catch {return true;}})()`), true);
  console.log("PASS: AliExpress DOM deduplication, hidden/foreign links, BRL prices, CSV 151-row rejection");
  await command("Browser.close").catch(() => {});
} finally {
  ws?.close(); server.close(); browser.kill();
}
