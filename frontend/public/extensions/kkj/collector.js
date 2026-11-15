// Runs only after the user invokes the extension, in the isolated page world.
// Deliberately self-contained: Chrome serializes this function for executeScript.
export function collectProducts() {
  const host = location.hostname.toLowerCase();
  if (
    location.protocol !== "https:" ||
    !(host === "mercadolivre.com.br" || host.endsWith(".mercadolivre.com.br"))
  ) {
    throw new Error(
      "Abra uma página do Mercado Livre Brasil para capturar produtos.",
    );
  }
  function canonical(value) {
    try {
      let url = new URL(value, location.href);
      // Advertising wrappers can contain the actual destination. Never visit them.
      if (
        url.hostname.endsWith(".mercadolivre.com.br") &&
        url.pathname.includes("/click")
      ) {
        const destination = url.searchParams.get("url");
        if (destination) url = new URL(destination);
      }
      if (
        url.protocol !== "https:" ||
        url.username ||
        url.password ||
        url.port ||
        !(
          url.hostname === "mercadolivre.com.br" ||
          url.hostname.endsWith(".mercadolivre.com.br")
        )
      )
        return null;
      const item = url.pathname.match(/(?:^|\/)MLB-?(\d+)(?:[-/]|$)/i);
      const catalog = url.pathname.match(/\/p\/(MLB\d+)(?:\/|$)/i);
      const wid = url.searchParams.get("wid");
      if ((!catalog && item) || (catalog && /^MLB\d+$/i.test(wid || ""))) {
        const id = catalog ? wid.toUpperCase() : `MLB${item[1]}`;
        return {
          key: id,
          url: `${url.origin}${url.pathname}${catalog ? `?wid=${id}` : ""}`,
        };
      }
      if (catalog)
        return {
          key: `catalog:${catalog[1].toUpperCase()}`,
          url: `https://www.mercadolivre.com.br/p/${catalog[1].toUpperCase()}`,
        };
    } catch {
      /* Not a product URL. */
    }
    return null;
  }
  function priceIn(root) {
    // Scope the amount to the card's main price, excluding installments and strikeout.
    const amounts = root.querySelectorAll(
      ".poly-price__current .andes-money-amount, .ui-search-price__second-line .andes-money-amount, .ui-pdp-price__second-line .andes-money-amount",
    );
    for (const amount of amounts) {
      if (
        amount.closest(
          "s, del, .andes-money-amount--previous, .ui-search-installments",
        )
      )
        continue;
      const fraction = amount
        .querySelector(".andes-money-amount__fraction")
        ?.textContent?.replace(/\D/g, "");
      const cents =
        amount
          .querySelector(".andes-money-amount__cents")
          ?.textContent?.trim() || "00";
      if (fraction && /^\d{1,2}$/.test(cents) && Number(fraction) > 0)
        return `${fraction}.${cents.padStart(2, "0")}`;
    }
    return null;
  }
  const products = new Map();
  function add(anchor, root, explicitUrl) {
    const target = canonical(explicitUrl || anchor?.href);
    if (!target) return;
    const title = (
      root.querySelector(
        ".poly-component__title, .ui-search-item__title, .ui-pdp-title, h2, h3",
      )?.textContent ||
      anchor?.getAttribute("title") ||
      anchor?.textContent ||
      ""
    )
      .trim()
      .replace(/\s+/g, " ")
      .slice(0, 500);
    const img = root.querySelector(
      "img.poly-component__picture, img.ui-search-result-image__element, img.ui-pdp-image, img",
    );
    let image =
      img?.getAttribute("data-src") ||
      img?.currentSrc ||
      img?.getAttribute("src") ||
      "";
    try {
      const url = new URL(image, location.href);
      image =
        url.protocol === "https:" &&
        (url.hostname === "mlstatic.com" ||
          url.hostname.endsWith(".mlstatic.com"))
          ? url.href
          : "";
    } catch {
      image = "";
    }
    const row = {
      product_url: target.url,
      title: title || target.key,
      price: priceIn(root),
      image_url: image.slice(0, 2048),
    };
    const previous = products.get(target.key);
    if (!previous) products.set(target.key, row);
    else {
      if (!previous.price && row.price) previous.price = row.price;
      if (!previous.image_url) previous.image_url = row.image_url;
      if (previous.title === target.key && title) previous.title = title;
    }
  }
  const mainProduct = document.querySelector(
    ".ui-pdp-container .ui-pdp-title, .ui-pdp-title",
  );
  if (mainProduct) {
    add(
      null,
      mainProduct.closest(".ui-pdp-container") || document,
      location.href,
    );
  }
  for (const anchor of document.querySelectorAll("a[href]")) {
    if (
      !anchor.getClientRects().length ||
      anchor.closest("[hidden], [aria-hidden='true']")
    )
      continue;
    const card = anchor.closest(
      ".poly-card, .ui-search-result, .ui-search-layout__item, .ui-recommendations-card, .andes-card",
    );
    // Accept product links in unfamiliar layouts, without borrowing another card's price.
    add(anchor, card || anchor);
    if (products.size >= 500) break;
  }
  return {
    source_url: location.href.split("#")[0].slice(0, 2048),
    items: [...products.values()],
  };
}
