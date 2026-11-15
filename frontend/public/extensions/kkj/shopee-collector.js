// Self-contained because Chrome serializes this function into the active tab.
export function collectShopeeProducts() {
  if (location.protocol !== "https:" || !/^(?:www\.)?shopee\.com\.br$/.test(location.hostname)) {
    throw new Error("Abra uma página de produtos da Shopee Brasil.");
  }
  const products = new Map();
  function add(value, anchor) {
    try {
      const url = new URL(value, location.href);
      if (url.protocol !== "https:" || !/^(?:www\.)?shopee\.com\.br$/.test(url.hostname) || url.username || url.password || url.port) return;
      const match = url.pathname.match(/\/product\/(\d+)\/(\d+)\/?$/) || url.pathname.match(/-i\.(\d+)\.(\d+)\/?$/);
      if (!match) return;
      const key = `${match[1]}/${match[2]}`;
      if (products.has(key) || products.size >= 50) return;
      const title = (anchor?.getAttribute("title") || anchor?.textContent || document.querySelector("h1")?.textContent || `Produto ${match[2]}`).trim().replace(/\s+/g, " ").slice(0, 500);
      products.set(key, { product_url: `https://shopee.com.br/product/${key}`, title, price: null, image_url: "" });
    } catch { /* Ignore unrelated and malformed URLs. */ }
  }
  add(location.href);
  for (const anchor of document.querySelectorAll("a[href]")) {
    if (anchor.closest("[hidden], [aria-hidden='true']")) continue;
    // Shopee uses display: contents on some links, so only their children have layout boxes.
    if (!anchor.getClientRects().length && !Array.from(anchor.children).some(child =>
      !child.matches("[hidden], [aria-hidden='true']") && child.getClientRects().length
    )) continue;
    add(anchor.href, anchor);
    if (products.size >= 50) break;
  }
  return { source_url: location.href.split("#")[0].slice(0, 2048), items: [...products.values()] };
}
