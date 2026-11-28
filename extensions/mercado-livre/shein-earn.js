// Runs in the extension's isolated page world and survives closing its popup.
export function prepareSheinEarnCapture(config) {
  if (
    location.protocol !== "https:" ||
    !/(^|\.)shein\.com$/i.test(location.hostname) ||
    !/^\/(?:[a-z]{2}\/)?affiliate(?:\/|$)/i.test(location.pathname)
  ) {
    throw new Error(
      "Abra o Centro de Afiliados da SHEIN para capturar pelo Ganhe.",
    );
  }
  if (
    !Array.isArray(config.items) ||
    !config.items.length ||
    config.items.length > 100 ||
    config.items.some((item) => !/^\d+$/.test(item.external_id || ""))
  ) {
    throw new Error(
      "Selecione de 1 a 100 produtos capturados no Centro de Afiliados.",
    );
  }
  const previous = globalThis.__ofertabotSheinEarn;
  if (previous?.running) return previous.snapshot();
  previous?.dispose();

  const record = {
    run_id: config.run_id,
    source_url: location.href,
    source_type: "shein_affiliate",
    items: config.items.map((item) => ({ ...item })),
    status: "ready",
    completed: 0,
    total: config.items.length,
    error: "",
  };
  let running = false;
  let cancelled = false;
  function pauseForManualEarn(event) {
    const target = event.target.closest?.("button");
    if (
      running &&
      event.isTrusted &&
      target &&
      /^ganhe$/i.test(target.textContent.trim())
    )
      cancelled = true;
  }
  document.addEventListener("click", pauseForManualEarn, true);
  const delay = (milliseconds) =>
    new Promise((resolve) => setTimeout(resolve, milliseconds));
  const captured = () =>
    record.items.filter((item) => item.affiliate_url && item.share_text);
  const panel = document.createElement("section");
  panel.id = "ofertabot-shein-earn";
  panel.setAttribute("aria-label", "Captura Ganhe do OfertaBot");
  panel.style.cssText =
    "position:fixed;bottom:12px;left:12px;right:12px;z-index:2147483647;max-width:600px;margin:auto;padding:14px;border:1px solid #777;border-radius:12px;background:#fff;color:#111;font:14px/1.4 system-ui;box-shadow:0 4px 24px #0004;max-height:48vh;overflow:auto";
  const title = document.createElement("strong");
  title.textContent = "OfertaBot · Captura pelo Ganhe";
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const instructions = document.createElement("p");
  instructions.textContent =
    "Toque em Iniciar e mantenha esta página aberta. O OfertaBot abre a prévia de cada produto e salva o link e o texto da oferta.";
  const controls = document.createElement("div");
  controls.style.cssText = "display:flex;flex-wrap:wrap;gap:8px";
  function button(label, action) {
    const node = document.createElement("button");
    node.type = "button";
    node.textContent = label;
    node.style.cssText =
      "padding:8px 10px;border:1px solid #999;border-radius:7px;background:#f5f5f5;color:#111;font:inherit;cursor:pointer";
    node.addEventListener("click", action);
    controls.append(node);
    return node;
  }
  const output = document.createElement("textarea");
  output.readOnly = true;
  output.setAttribute("aria-label", "Links afiliados capturados pelo Ganhe");
  output.style.cssText =
    "box-sizing:border-box;width:100%;height:65px;margin-top:10px;border:1px solid #999;border-radius:6px;padding:6px;background:#fff;color:#111;font:12px monospace";
  const start = button("Iniciar captura", () => void run());
  const stop = button("Parar", () => {
    cancelled = true;
  });
  async function copy(messages) {
    const items = captured();
    const text = items
      .map((item) => (messages ? item.share_text : item.affiliate_url))
      .join(messages ? "\n\n" : "\n");
    output.value = text;
    try {
      await navigator.clipboard.writeText(text);
      status.textContent = `${items.length} ${messages ? "mensagens copiadas" : "links afiliados copiados"}.`;
    } catch {
      output.focus();
      output.select();
      status.textContent =
        "O conteúdo está selecionado no campo abaixo. Use Copiar no navegador.";
    }
  }
  const copyLinks = button("Copiar links afiliados", () => void copy(false));
  const copyMessages = button("Copiar mensagens", () => void copy(true));
  const download = button("Baixar captura", () => {
    const url = URL.createObjectURL(
      new Blob(
        [JSON.stringify({ source_url: record.source_url, items: captured() })],
        { type: "application/json" },
      ),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `shein-ganhe-${record.run_id}.json`;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  const close = button("Fechar", () => controller.dispose());
  panel.append(title, instructions, status, controls, output);
  document.body.append(panel);

  function render() {
    record.completed = captured().length;
    start.disabled = running || record.status === "completed";
    start.textContent =
      record.completed || record.status === "paused"
        ? "Retomar captura"
        : "Iniciar captura";
    stop.disabled = !running;
    close.disabled = running;
    copyLinks.disabled =
      copyMessages.disabled =
      download.disabled =
        !record.completed;
    status.textContent =
      record.error ||
      `${record.completed}/${record.total} produtos com link e mensagem capturados${running ? " · capturando…" : ""}`;
    output.value = captured()
      .map((item) => item.affiliate_url)
      .join("\n");
  }
  async function save() {
    render();
    await chrome.storage.local.set({
      sheinEarnCapture: JSON.parse(JSON.stringify(record)),
    });
  }
  function visible(node) {
    return (
      node &&
      !node.closest('[hidden], [aria-hidden="true"]') &&
      node.getClientRects().length > 0 &&
      getComputedStyle(node).visibility !== "hidden"
    );
  }
  function shareModal() {
    return [
      ...document.querySelectorAll('[class*="style_shareContainer__"]'),
    ].find(visible);
  }
  async function waitFor(read, milliseconds, message) {
    const deadline = Date.now() + milliseconds;
    while (Date.now() < deadline) {
      if (cancelled) throw new Error("Captura pausada.");
      const result = read();
      if (result) return result;
      await delay(150);
    }
    throw new Error(message);
  }
  async function closeShare() {
    const modal = shareModal();
    if (!modal) return;
    const closeButton = modal.querySelector('[class*="style_close__"]');
    if (!visible(closeButton))
      throw new Error(
        "Feche a prévia aberta na SHEIN e toque em Retomar captura.",
      );
    closeButton.click();
    await waitFor(
      () => !shareModal(),
      5000,
      "A prévia da SHEIN permaneceu aberta. Feche-a e retome a captura.",
    );
  }
  function readReply(modal, expectedId) {
    const text = modal
      .querySelector('[class*="style_previewContent__"]')
      ?.textContent?.trim();
    if (!text) return null;
    const links = [
      ...new Set(
        [
          ...text.matchAll(
            /https:\/\/[^\s<>"'\u200e\u200f\u202a-\u202e\u2066-\u2069]+/g,
          ),
        ].map((match) => match[0]),
      ),
    ];
    const allowed = links.filter((value) => {
      try {
        const url = new URL(value);
        return (
          url.protocol === "https:" &&
          (url.hostname === "shein.com" ||
            url.hostname.endsWith(".shein.com")) &&
          !url.username &&
          !url.password &&
          !url.port
        );
      } catch {
        return false;
      }
    });
    const short = allowed.filter(
      (value) => new URL(value).hostname === "onelink.shein.com",
    );
    const candidates = short.length ? short : allowed;
    if (!candidates.length) return null;
    if (candidates.length !== 1)
      throw new Error(
        "A prévia retornou mais de um link. Confira o produto na SHEIN antes de retomar.",
      );
    const link = candidates[0];
    if (link.length > 2048 || text.length > 20000)
      throw new Error(
        "A mensagem da SHEIN ultrapassou o tamanho suportado. Confira esse produto manualmente.",
      );
    const productId = new URL(link).pathname.match(/-p-(\d+)\.html$/)?.[1];
    if (productId && productId !== expectedId)
      throw new Error(
        "A SHEIN retornou a prévia de outro produto. Feche-a e retome a captura.",
      );
    if (
      captured().some(
        (item) =>
          item.affiliate_url === link && item.external_id !== expectedId,
      )
    ) {
      throw new Error(
        "A SHEIN repetiu o link de outro produto. A captura foi pausada para conferir a associação.",
      );
    }
    return {
      affiliate_url: link,
      share_text: text,
      affiliate_generated_at: new Date().toISOString(),
    };
  }
  async function run() {
    if (running) return;
    running = true;
    cancelled = false;
    record.status = "running";
    record.error = "";
    try {
      for (let index = 0; index < record.items.length; index++) {
        const item = record.items[index];
        if (item.affiliate_url && item.share_text) continue;
        await save();
        await closeShare();
        const card = [
          ...document.querySelectorAll('[data-id][class*="_commodityCard__"]'),
        ].find(
          (node) =>
            node.getAttribute("data-id") === item.external_id && visible(node),
        );
        const earn =
          card &&
          [...card.querySelectorAll("button")].find(
            (node) => /^ganhe$/i.test(node.textContent.trim()) && visible(node),
          );
        if (!earn || earn.disabled)
          throw new Error(
            `${item.title}: o botão Ganhe está indisponível. Carregue o produto na página e retome.`,
          );
        card.scrollIntoView({ block: "center" });
        earn.click();
        const reply = await waitFor(
          () => {
            const modal = shareModal();
            return modal && readReply(modal, item.external_id);
          },
          20000,
          `${item.title}: a SHEIN não retornou a prévia com link. Confira a conta e a página e retome a captura.`,
        );
        record.items[index] = { ...item, ...reply };
        await save();
        await closeShare();
        await delay(500);
        if (cancelled) throw new Error("Captura pausada.");
      }
      record.status = "completed";
    } catch (error) {
      record.status = "paused";
      record.error = cancelled
        ? "Captura pausada. Os resultados já capturados estão salvos."
        : error.message;
    } finally {
      running = false;
      try {
        await save();
      } catch {
        status.textContent =
          "Falha ao salvar no navegador. Copie ou baixe os resultados neste painel antes de fechar a página.";
      }
    }
  }
  const controller = {
    get running() {
      return running;
    },
    snapshot() {
      return JSON.parse(JSON.stringify(record));
    },
    dispose() {
      if (!running) {
        document.removeEventListener("click", pauseForManualEarn, true);
        panel.remove();
        delete globalThis.__ofertabotSheinEarn;
      }
    },
  };
  globalThis.__ofertabotSheinEarn = controller;
  render();
  void save().catch(() => {
    status.textContent =
      "Falha ao preparar o armazenamento. Tente novamente pela extensão.";
  });
  return controller.snapshot();
}
