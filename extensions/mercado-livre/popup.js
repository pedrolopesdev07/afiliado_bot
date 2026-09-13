import { collectProducts } from "./collector.js";
import { collectAliExpressProducts } from "./aliexpress-collector.js";
import { linksCsv } from "./csv.js";

const el = (id) => document.getElementById(id);
let draft = { id: crypto.randomUUID(), source_url: "", items: [] };
let selected = new Set();
let busy = false;
let savedDrafts = {};
const isAli = () => { try { const host = new URL(draft.source_url).hostname; return host === "aliexpress.com" || host.endsWith(".aliexpress.com"); } catch { return false; } };
const limit = () => isAli() ? 150 : 30;
const market = () => isAli() ? "aliexpress" : "mercado-livre";
function message(text, error = false) {
  el("message").textContent = text;
  el("message").className = error ? "error" : "";
}
async function persist() {
  savedDrafts[market()] = { draft, selected: [...selected] };
  await chrome.storage.local.set({
    savedDrafts,
    draft,
    selected: [...selected],
    systemUrl: el("system-url").value,
    name: el("name").value,
  });
}
function render() {
  el("products").replaceChildren();
  draft.items.forEach((item, index) => {
    const label = document.createElement("label");
    label.className = "product";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = selected.has(index);
    checkbox.addEventListener("change", async () => {
      if (checkbox.checked && selected.size >= limit()) {
        checkbox.checked = false;
        message(`O lote aceita no máximo ${limit()} produtos.`, true);
        return;
      }
      checkbox.checked ? selected.add(index) : selected.delete(index);
      draft.id = crypto.randomUUID();
      render();
      await persist();
    });
    const span = document.createElement("span");
    span.textContent = item.title;
    const price = document.createElement("small");
    price.textContent = item.price
      ? `R$ ${Number(item.price).toLocaleString("pt-BR", { minimumFractionDigits: 2 })} · conferir condições`
      : "Preço não identificado — complete na revisão";
    span.append(price);
    label.append(checkbox, span);
    el("products").append(label);
  });
  el("count").textContent =
    `${selected.size}/${limit()} selecionados · ${draft.items.length} capturados`;
  el("copy").disabled = el("send").disabled = busy || !selected.size;
  el("capture").disabled = busy;
  el("csv").hidden = el("csv-options").hidden = !isAli();
  el("csv").disabled = busy || !selected.size;
  el("next").hidden = !isAli();
  el("next").disabled = busy || draft.items.length <= limit();
  el("select").textContent = `Selecionar primeiros ${limit()}`;
  el("intro").textContent = `Mercado Livre: até 30 produtos. AliExpress: até 150 links por CSV.`;
}
function rows() {
  return draft.items.filter((_, index) => selected.has(index));
}
async function action(fn) {
  busy = true;
  render();
  try {
    await fn();
  } catch (error) {
    message(
      error.message || "Não foi possível concluir. Tente novamente.",
      true,
    );
  } finally {
    busy = false;
    render();
  }
}
el("capture").addEventListener("click", () =>
  action(async () => {
    const [tab] = await chrome.tabs.query({
      active: true,
      currentWindow: true,
    });
    if (!tab?.id) throw new Error("Abra uma página do Mercado Livre ou AliExpress.");
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: tab.url && new URL(tab.url).hostname.endsWith("aliexpress.com") ? collectAliExpressProducts : collectProducts,
    });
    if (!result?.result)
      throw new Error(
        "Abra uma página de produtos do Mercado Livre ou AliExpress e tente novamente.",
      );
    const capture = result.result;
    const captureHost = new URL(capture.source_url).hostname;
    const nextMarket = captureHost === "aliexpress.com" || captureHost.endsWith(".aliexpress.com") ? "aliexpress" : "mercado-livre";
    if (nextMarket !== market()) {
      await persist();
      const saved = savedDrafts[nextMarket];
      draft = saved?.draft || { id: crypto.randomUUID(), source_url: capture.source_url, items: [] };
      selected = new Set(saved?.selected || []);
    }
    // Repeated capture of the same page enriches the saved draft without duplicating links.
    if (!isAli() && draft.source_url !== capture.source_url) {
      draft.items = [];
      selected.clear();
    }
    const byUrl = new Map(
      draft.items.map((item, index) => [item.product_url, index]),
    );
    for (const item of capture.items) {
      if (byUrl.has(item.product_url)) {
        const index = byUrl.get(item.product_url);
        draft.items[index] = {
          ...item,
          price: item.price || draft.items[index].price,
        };
      } else if (draft.items.length < 500) {
        byUrl.set(item.product_url, draft.items.length);
        draft.items.push(item);
        if (selected.size < limit()) selected.add(draft.items.length - 1);
      }
    }
    draft.source_url = capture.source_url;
    draft.id = crypto.randomUUID();
    await persist();
    message(
      capture.items.length
        ? "Captura concluída. Confira a seleção abaixo."
        : "Nenhum produto identificado. Abra uma busca ou role para carregar os produtos.",
    );
  }),
);
el("select").addEventListener("click", () =>
  action(async () => {
    selected = new Set(draft.items.slice(0, limit()).map((_, i) => i));
    draft.id = crypto.randomUUID();
    await persist();
  }),
);
el("next").addEventListener("click", () => action(async () => {
  const offset = selected.size ? Math.max(...selected) + 1 : 0;
  const start = offset < draft.items.length ? offset : 0;
  selected = new Set(draft.items.slice(start, start + limit()).map((_, i) => start + i));
  draft.id = crypto.randomUUID();
  await persist();
  message(`Selecionados os produtos ${start + 1} a ${start + selected.size}. Exporte ou abra este lote no sistema.`);
}));
el("clear").addEventListener("click", () =>
  action(async () => {
    draft = { id: crypto.randomUUID(), source_url: draft.source_url, items: [] };
    selected.clear();
    await persist();
    message("Captura local limpa.");
  }),
);
el("copy").addEventListener("click", () =>
  action(async () => {
    await navigator.clipboard.writeText(
      rows()
        .map((item) => item.product_url)
        .join("\n"),
    );
    message("Links copiados na ordem selecionada.");
  }),
);
el("send").addEventListener("click", () =>
  action(async () => {
    const url = new URL(el("system-url").value.trim());
    if (
      url.username ||
      url.password ||
      !(
        url.protocol === "https:" ||
        (url.protocol === "http:" &&
          ["localhost", "127.0.0.1"].includes(url.hostname))
      )
    )
      throw new Error("Use HTTPS para o sistema ou HTTP apenas em localhost.");
    if (url.pathname !== "/" || url.search || url.hash)
      throw new Error(
        "Informe apenas o endereço inicial do sistema, sem caminhos. Ex.: https://ofertas.exemplo.com",
      );
    const payload = {
      capture_key: draft.id,
      name: el("name").value.trim() || (isAli() ? "Captura AliExpress" : "Captura Mercado Livre"),
      source_url: draft.source_url,
      items: rows(),
    };
    url.pathname = `/${market()}/capturas`;
    url.hash = encodeURIComponent(JSON.stringify(payload));
    await persist();
    await chrome.tabs.create({ url: url.href });
    message(
      "Lote aberto no sistema. Clique em Salvar lote para guardar na sua conta.",
    );
  }),
);
el("system-url").addEventListener("change", () => {
  persist().catch(() => message("Não foi possível salvar o endereço.", true));
});
el("name").addEventListener("change", () => {
  draft.id = crypto.randomUUID();
  persist().catch(() => message("Não foi possível salvar o nome.", true));
});
try {
  const saved = await chrome.storage.local.get([
    "savedDrafts",
    "draft",
    "selected",
    "systemUrl",
    "name",
  ]);
  savedDrafts = saved.savedDrafts || {};
  if (saved.draft?.items) draft = saved.draft;
  selected = new Set(
    (saved.selected || [])
      .filter((i) => Number.isInteger(i) && i >= 0 && i < draft.items.length)
      .slice(0, limit()),
  );
  el("system-url").value = saved.systemUrl || "http://localhost:3000";
  el("name").value = saved.name || "";
  render();
} catch {
  message("Não foi possível recuperar a captura local.", true);
}

el("csv").addEventListener("click", () => action(async () => {
  const csv = linksCsv(rows().map(row => row.product_url), el("csv-header").value);
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `aliexpress-${draft.id}.csv`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  await persist();
  message(`${rows().length} links exportados. Envie o CSV em Gerar Links (Batch) no portal AliExpress.`);
}));
