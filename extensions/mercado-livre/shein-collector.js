// Self-contained because executeScript serializes this function into the page.
export function collectSheinProducts() {
  if (
    location.protocol !== "https:" ||
    !/(^|\.)shein\.com$/i.test(location.hostname)
  ) {
    throw new Error("Abra uma página da SHEIN para capturar os produtos.");
  }
  const products = new Map();
  const money = (value) => {
    const match = value?.match(/R\$\s*([\d.]+,\d{2})/);
    return match ? Number(match[1].replace(/\./g, "").replace(",", ".")) : null;
  };
  function productUrl(value) {
    try {
      const url = new URL(value, location.href);
      const identity = url.pathname.match(/-p-(\d+)\.html$/);
      if (
        identity &&
        url.protocol === "https:" &&
        /(^|\.)shein\.com$/i.test(url.hostname) &&
        !url.username &&
        !url.password &&
        !url.port
      ) {
        return { id: identity[1], url: `https://br.shein.com${url.pathname}` };
      }
    } catch {
      // Ignore links that do not identify a SHEIN product.
    }
    return null;
  }
  function addProduct(card, target, anchor) {
    if (!target || products.size >= 500) return;
    if (
      card.closest('[hidden], [aria-hidden="true"]') ||
      getComputedStyle(card).display === "none"
    )
      return;
    if (
      !card.getClientRects().length &&
      ![...card.querySelectorAll("img")].some(
        (img) => img.getClientRects().length,
      )
    )
      return;
    const img =
      card.querySelector('[class*="_imageContainer__"] img') ||
      card.querySelector("img");
    const title = (
      card.querySelector('[class*="_goodsName__"]')?.textContent ||
      anchor?.getAttribute("aria-label") ||
      anchor?.getAttribute("title") ||
      img?.alt ||
      anchor?.textContent ||
      ""
    )
      .trim()
      .replace(/\s+/g, " ")
      .slice(0, 500);
    if (title.length < 3 || /^R\$/.test(title)) return;
    const walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    const parts = [];
    while (walker.nextNode()) {
      if (
        !walker.currentNode.parentElement.closest(
          's, del, [hidden], [aria-hidden="true"]',
        )
      ) {
        parts.push(walker.currentNode.textContent);
      }
    }
    const text = parts.join(" ");
    // Use the main price node. Savings and crossed-out amounts are separate values.
    const priceNode = card.querySelector(
      '[class*="_amount__"], .product-item__camecase, .product-item__price, .goods-price, [class*="sale-price"], [class*="salePrice"]',
    );
    const priceText =
      priceNode?.textContent ||
      text.replace(/Economize\s*R\$\s*[\d.]+,\d{2}/gi, "");
    const price = money(priceText);
    const originalNode = card.querySelector(
      'del, s, [class*="original-price"], [class*="origin-price"]',
    );
    const original = money(originalNode?.textContent);
    const discountText =
      card.querySelector('[class*="_discounts__"]')?.textContent || text;
    const discount =
      discountText.match(/(?:^|\s|[^\d])-\s*(\d{1,2})\s*%/) ||
      text.match(/(\d{1,2})\s*%\s*OFF/i);
    const sales = text.match(/([\d.,]+)\s*(k|mil)?\+?\s*vendid[oa]s?/i);
    let image = "";
    for (const value of [
      img?.currentSrc,
      img?.getAttribute("src"),
      img?.getAttribute("data-src"),
    ]) {
      if (!value) continue;
      try {
        const candidate = new URL(value, location.href);
        if (
          candidate.protocol === "http:" &&
          /(^|\.)ltwebstatic\.com$/.test(candidate.hostname)
        ) {
          candidate.protocol = "https:";
        }
        if (
          candidate.protocol === "https:" &&
          /(^|\.)(shein\.com|ltwebstatic\.com)$/.test(candidate.hostname)
        ) {
          image = candidate.href;
          break;
        }
      } catch {
        // A lazy image may still have an empty or placeholder source.
      }
    }
    const item = {
      product_url: target.url,
      external_id: target.id,
      title,
      image_url: image,
      price: price > 0 ? price.toFixed(2) : null,
      original_price:
        original > price && price > 0 ? original.toFixed(2) : null,
      discount_percentage: discount
        ? Number(discount[1])
        : original > price && price > 0
          ? Math.floor(((original - price) * 100) / original)
          : 0,
      sales_count: sales
        ? Math.floor(
            Number(
              sales[1].replace(/\.(?=\d{3}(?:\D|$))/g, "").replace(",", "."),
            ) * (sales[2] ? 1000 : 1),
          )
        : null,
      national_shipping: /envio nacional/i.test(text),
      is_promotion: Boolean(
        discount ||
        (original > price && price > 0) ||
        /oferta rel[aâ]mpago/i.test(text),
      ),
      category_name:
        card
          .querySelector('[class*="card-item_inMark__"]')
          ?.textContent?.trim()
          .replace(/^em\s+/i, "")
          .slice(0, 150) ||
        document.querySelector("h1")?.textContent?.trim().slice(0, 150) ||
        "",
      currency: "BRL",
    };
    const previous = products.get(target.id);
    if (!previous || (!previous.price && item.price))
      products.set(target.id, item);
  }
  // Affiliate cards carry the product ID on a div and open through click handlers.
  for (const card of document.querySelectorAll(
    '[data-id][class*="_commodityCard__"]',
  )) {
    const id = card.getAttribute("data-id");
    if (!/^\d+$/.test(id || "")) continue;
    addProduct(card, productUrl(`https://br.shein.com/product-p-${id}.html`));
  }
  for (const anchor of document.querySelectorAll('a[href*="-p-"]')) {
    const card =
      anchor.closest(
        'li, [role="listitem"], .S-product-item, .product-list__item, .product-card',
      ) || anchor;
    addProduct(card, productUrl(anchor.href), anchor);
  }
  return {
    source_url: location.href,
    source_type: /^\/(?:[a-z]{2}\/)?affiliate(?:\/|$)/i.test(location.pathname)
      ? "shein_affiliate"
      : "shein_catalog",
    items: [...products.values()],
  };
}
