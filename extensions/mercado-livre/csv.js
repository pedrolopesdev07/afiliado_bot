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
