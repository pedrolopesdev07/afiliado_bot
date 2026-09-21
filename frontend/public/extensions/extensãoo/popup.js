import { collectProducts } from "./collector.js";
import { collectAliExpressProducts } from "./aliexpress-collector.js";
import { productsCsv } from "./csv.js";

const el = (id) => document.getElementById(id);
let draft = { id: crypto.randomUUID(), source_url: "", items: [] };
let selected = new Set();
let busy = false;
let savedDrafts = {};
let activeMarket = "mercado-livre";
const isAli = () => activeMarket === "aliexpress";
const limit = () => isAli() ? 150 : 30;
const market = () => activeMarket;
function message(text, error = false) {
  el("message").textContent = text;
  el("message").className = error ? "error" : "";
}
async function persist() {
  savedDrafts[market()] = { draft, selected: [...selected], name: el("name").value };
  await chrome.storage.local.set({
    savedDrafts,
    draft,
    selected: [...selected],
    activeMarket,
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
    if (item.image_url) {
      const image = document.createElement("img");
      image.src = item.image_url;
      image.alt = "";
      image.width = image.height = 48;
      image.style.objectFit = "contain";
      image.referrerPolicy = "no-referrer";
      span.prepend(image);
    }
    label.append(checkbox, span);
    el("products").append(label);
  });
  el("count").textContent =
    `${selected.size}/${limit()} selecionados · ${draft.items.length} capturados`;
  el("copy").disabled = busy || !selected.size;
  el("capture").disabled = busy;
  el("csv").hidden = !isAli();
  el("csv").disabled = busy || !selected.size;
  el("next").hidden = !isAli();
  el("next").disabled = busy || draft.items.length <= limit();
  el("select").textContent = `Selecionar primeiros ${limit()}`;
  document.body.dataset.market = activeMarket;
  for (const button of document.querySelectorAll("[data-store]")) {
    button.setAttribute("aria-pressed", String(button.dataset.store === activeMarket));
    button.disabled = busy;
  }
  el("heading").textContent = isAli() ? "Ofertas do AliExpress" : "Achados do Mercado Livre";
  el("intro").textContent = isAli()
    ? "Capture os produtos, exporte e continue a revisão no sistema."
    : "Capture os produtos da página e copie os links selecionados.";
}
for (const button of document.querySelectorAll("[data-store]")) {
  button.addEventListener("click", () => action(async () => {
    await persist();
    activeMarket = button.dataset.store;
    const saved = savedDrafts[activeMarket];
    draft = saved?.draft || { id: crypto.randomUUID(), source_url: "", items: [] };
    el("name").value = saved?.name || "";
    selected = new Set((saved?.selected || []).filter(i => Number.isInteger(i) && i >= 0 && i < draft.items.length).slice(0, limit()));
    await persist();
    message(isAli() ? "AliExpress selecionado. Abra a página que deseja capturar." : "Mercado Livre selecionado. Abra a página que deseja capturar.");
  }));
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
      func: isAli() ? collectAliExpressProducts : collectProducts,
    });
    if (!result?.result)
      throw new Error(
        "Abra uma página de produtos do Mercado Livre ou AliExpress e tente novamente.",
      );
    const capture = result.result;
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
          image_url: item.image_url || draft.items[index].image_url,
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
  message(`Selecionados os produtos ${start + 1} a ${start + selected.size}. Confira e exporte a seleção.`);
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
el("name").addEventListener("change", () => {
  draft.id = crypto.randomUUID();
  persist().catch(() => message("Não foi possível salvar o nome.", true));
});
try {
  const saved = await chrome.storage.local.get([
    "savedDrafts",
    "draft",
    "selected",
    "activeMarket",
    "name",
  ]);
  savedDrafts = saved.savedDrafts || {};
  if (saved.draft?.items) draft = saved.draft;
  activeMarket = saved.activeMarket === "aliexpress" || (!saved.activeMarket && draft.source_url.includes("aliexpress.com")) ? "aliexpress" : "mercado-livre";
  if (savedDrafts[activeMarket]?.draft) draft = savedDrafts[activeMarket].draft;
  selected = new Set(
    (savedDrafts[activeMarket]?.selected || saved.selected || [])
      .filter((i) => Number.isInteger(i) && i >= 0 && i < draft.items.length)
      .slice(0, limit()),
  );
  el("name").value = savedDrafts[activeMarket]?.name || saved.name || "";
  render();
} catch {
  message("Não foi possível recuperar a captura local.", true);
}

el("csv").addEventListener("click", () => action(async () => {
  const csv = productsCsv(rows());
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  const name = el("name").value.trim().replace(/[^\p{L}\p{N}_-]+/gu, "-").slice(0, 80);
  anchor.download = `aliexpress-produtos-${name || draft.id}.csv`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  await persist();
  message(`${rows().length} produtos exportados com os dados capturados. Importe este CSV no sistema, em AliExpress.`);
}));
