export function linksCsv(urls, header = "") {
  if (!urls.length || urls.length > 150) throw new Error("Selecione de 1 a 150 links.");
  const cells = urls.map(value => {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password || url.port ||
        !(url.hostname === "aliexpress.com" || url.hostname.endsWith(".aliexpress.com")) ||
        !/^\/item\/\d+\.html$/.test(url.pathname)) throw new Error("Link de anúncio AliExpress inválido.");
    return `"${url.href.replace(/"/g, '""')}"`;
  });
  if (header.trim()) {
    if (/^[=+@-]/.test(header.trim()) || /[\r\n]/.test(header)) throw new Error("Cabeçalho inválido.");
    cells.unshift(`"${header.trim().replace(/"/g, '""')}"`);
  }
  return cells.join("\r\n") + "\r\n";
}

// Self-contained import for OfertaBot. Portal links keep their original format
// through linksCsv, which is now offered by the system after product review.
export function productsCsv(products) {
  linksCsv(products.map(product => product.product_url));
  const cell = value => {
    let text = String(value ?? "");
    if (/^\s*[=+@-]/.test(text) || /^[\t\r\n]/.test(text)) text = "'" + text;
    return `"${text.replace(/"/g, '""')}"`;
  };
  const rows = [["product_url", "title", "image_url", "price", "currency"]];
  for (const product of products) {
    const price = product.price == null || product.price === "" ? "" : String(product.price);
    if (price && (!/^\d+(?:\.\d{1,2})?$/.test(price) || Number(price) <= 0)) {
      throw new Error("Preço inválido na captura. Capture o produto novamente.");
    }
    rows.push([product.product_url, product.title, product.image_url || "", price, "BRL"]);
  }
  return "\ufeff" + rows.map(row => row.map(cell).join(",")).join("\r\n") + "\r\n";
}
