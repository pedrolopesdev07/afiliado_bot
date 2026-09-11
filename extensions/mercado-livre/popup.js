import { collectProducts } from "./collector.js";

const el = (id) => document.getElementById(id);
let draft = { id: crypto.randomUUID(), source_url: "", items: [] };
let selected = new Set();
let busy = false;
function message(text, error = false) {
  el("message").textContent = text;
  el("message").className = error ? "error" : "";
}
async function persist() {
  await chrome.storage.local.set({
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
      if (checkbox.checked && selected.size >= 30) {
        checkbox.checked = false;
        message("O lote aceita no máximo 30 produtos.", true);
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
    `${selected.size}/30 selecionados · ${draft.items.length} capturados`;
  el("copy").disabled = el("send").disabled = busy || !selected.size;
  el("capture").disabled = busy;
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
    if (!tab?.id) throw new Error("Abra uma página do Mercado Livre.");
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: collectProducts,
    });
    if (!result?.result)
      throw new Error(
        "Abra uma página de produtos do Mercado Livre e tente novamente.",
      );
    const capture = result.result;
    // Repeated capture of the same page enriches the saved draft without duplicating links.
    if (draft.source_url !== capture.source_url) {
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
        if (selected.size < 30) selected.add(draft.items.length - 1);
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
    selected = new Set(draft.items.slice(0, 30).map((_, i) => i));
    draft.id = crypto.randomUUID();
    await persist();
  }),
);
el("clear").addEventListener("click", () =>
  action(async () => {
    draft = { id: crypto.randomUUID(), source_url: "", items: [] };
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
      name: el("name").value.trim() || "Captura Mercado Livre",
      source_url: draft.source_url,
      items: rows(),
    };
    url.pathname = "/mercado-livre/capturas";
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
    "draft",
    "selected",
    "systemUrl",
    "name",
  ]);
  if (saved.draft?.items) draft = saved.draft;
  selected = new Set(
    (saved.selected || [])
      .filter((i) => Number.isInteger(i) && i >= 0 && i < draft.items.length)
      .slice(0, 30),
  );
  el("system-url").value = saved.systemUrl || "http://localhost:3000";
  el("name").value = saved.name || "";
  render();
} catch {
  message("Não foi possível recuperar a captura local.", true);
}
