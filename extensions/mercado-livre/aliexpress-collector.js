// Serialized by executeScript; keep every helper inside the function.
export function collectAliExpressProducts() {
  const host = location.hostname.toLowerCase();
  if (location.protocol !== "https:" || !(host === "aliexpress.com" || host.endsWith(".aliexpress.com")))
    throw new Error("Abra uma página do AliExpress para capturar anúncios.");
  const products = new Map();
  function money(text) {
    // A discount appended to the amount (R$28,19-6%) is not a price range.
    text = text.replace(/\s*[-–]\s*\d+(?:[.,]\d+)?\s*%\s*$/, "");
    if (/\d\s*[-–]\s*(?:R\$|BRL|\d)|\d+\s*x\s*(?:R\$|BRL)/i.test(text)) return null;
    const match = text.replace(/\u00a0/g, " ").match(/(?:R\$|BRL)\s*([\d][\d.,\s]*)/i);
    if (!match) return null;
    let amount = match[1].trim().replace(/\s/g, "");
    if (amount.includes(",")) amount = amount.replace(/\./g, "").replace(",", ".");
    else if (/^\d{1,3}(\.\d{3})+$/.test(amount)) amount = amount.replace(/\./g, "");
    return /^\d+(?:\.\d{1,2})?$/.test(amount) && Number(amount) > 0 ? Number(amount).toFixed(2) : null;
  }
  function priceIn(root) {
    const excluded = "s, del, [hidden], [aria-hidden='true'], [class*='original' i], [class*='installment' i], [class*='old' i], [class*='shipping' i], [class*='coupon' i]";
    const candidates = [];
    // Hashed class names vary between search, promotions and product pages.
    // Require an isolated BRL amount, never parse an entire card's text.
    for (const node of root.querySelectorAll("[class*='price' i], span, div")) {
      if (node.closest(excluded)) continue;
      const value = node.textContent.trim();
      if (!/^(?:R\$|BRL)\s*\d[\d.,\s]*(?:[-–]\s*\d+(?:[.,]\d+)?\s*%)?$/i.test(value)) continue;
      const amount = money(value);
      if (amount) candidates.push(amount);
    }
    const amounts = [...new Set(candidates)];
    return amounts.length === 1 ? amounts[0] : null;
  }
  function imageIn(root) {
    for (const img of root.querySelectorAll("img")) {
      for (const value of [img.getAttribute("data-src"), img.getAttribute("data-lazy-src"), img.currentSrc, img.getAttribute("src"), ...(img.getAttribute("srcset") || "").split(",").map(part => part.trim().split(/\s+/)[0])]) {
        if (!value) continue;
        try {
          const url = new URL(value, location.href);
          if (url.protocol === "https:" && !url.username && !url.password && !url.port &&
              (url.hostname === "alicdn.com" || url.hostname.endsWith(".alicdn.com"))) return url.href;
        } catch { /* Try the next loaded or lazy image. */ }
      }
    }
    return "";
  }
  function canonical(value) {
    try {
      const url = new URL(value, location.href);
      if (url.protocol !== "https:" || url.username || url.password || url.port ||
          !(url.hostname === "aliexpress.com" || url.hostname.endsWith(".aliexpress.com"))) return null;
      const match = url.pathname.match(/^\/(?:item|i)\/(\d+)\.html$/);
      return match ? { id: match[1], url: `https://www.aliexpress.com/item/${match[1]}.html` } : null;
    } catch { return null; }
  }
  function add(value, root, anchor) {
    const target = canonical(value);
    if (!target) return;
    const img = root.querySelector("img");
    const title = (root.querySelector("h1, h2, h3, [class*='title--'], [class*='Title--']")?.textContent ||
      anchor?.getAttribute("title") || img?.alt || anchor?.textContent || `Produto ${target.id}`).trim().replace(/\s+/g, " ").slice(0, 500);
    const image = imageIn(root);
    // Import only an explicitly BRL current price. Other currencies require review.
    let price = null;
    for (const node of root.querySelectorAll("[class*='price--current'], [class*='price-current'], [class*='price--sale'], [class*='price-sale'], [class*='Price--current'], [class*='price-default--current'], [class*='price--'] [class*='current'], [class*='sale-price'], [class*='salePrice'], [class*='SnowPrice'], [class*='snow-price']")) {
      if (node.closest("s, del, [class*='original'], [class*='installment']")) continue;
      price = money(node.textContent);
      if (price) break;
    }
    if (!price) price = priceIn(root);
    const row = { product_url: target.url, title: title || `Produto ${target.id}`, image_url: image.slice(0, 2048), price };
    const previous = products.get(target.id);
    if (!previous) products.set(target.id, row);
    else {
      if (!previous.price) previous.price = price;
      if (!previous.image_url) previous.image_url = row.image_url;
      if (previous.title === `Produto ${target.id}`) previous.title = row.title;
    }
  }
  if (canonical(location.href)) add(location.href, document.querySelector("[class*='product-main']") || document, null);
  for (const anchor of document.querySelectorAll("a[href]")) {
    if (!anchor.getClientRects().length || anchor.closest("[hidden], [aria-hidden='true']")) continue;
    const root = anchor.closest("[class*='search-item-card'], [class*='list--gallery'], [class*='product-card'], [class*='search-card-item'], [class*='SearchProductCard'], [class*='product-snippet'], [class*='card--out-wrapper']") || anchor;
    add(anchor.href, root, anchor);
    if (products.size >= 500) break;
  }
  return { source_url: location.href.split("#")[0].slice(0, 2048), items: [...products.values()] };
}
