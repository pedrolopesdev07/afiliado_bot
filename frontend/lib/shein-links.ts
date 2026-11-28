export type SheinProduct = {
  product_url: string;
  title: string;
  image_url: string;
  price: string | null;
  original_price: string | null;
  original_price_estimated?: boolean;
  discount_percentage: number;
  sales_count: number | null;
  national_shipping: boolean;
  is_promotion: boolean;
  category_name: string;
  currency: string;
  affiliate_url?: string | null;
  affiliate_generated_at?: string | null;
  share_text?: string | null;
};

export type SheinCapture = { source_url: string; items: SheinProduct[] };

export function withSheinOriginalPrice(item: SheinProduct): SheinProduct {
  if (item.original_price && !item.original_price_estimated) return item;
  const price = Number(item.price);
  const discount = Number(item.discount_percentage);
  const original = price / (1 - discount / 100);
  if (!(
    price > 0 &&
    discount > 0 &&
    discount < 100 &&
    Number.isFinite(original)
  ))
    return { ...item, original_price: null, original_price_estimated: false };
  const rounded = Math.round((original + Number.EPSILON) * 100) / 100;
  if (rounded <= price || rounded > 9999999999.99)
    return { ...item, original_price: null, original_price_estimated: false };
  return {
    ...item,
    original_price: rounded.toFixed(2),
    original_price_estimated: true,
  };
}

export function returnedSheinLinks(
  items: SheinProduct[],
  text: string,
  confirmedOrder: boolean,
): SheinProduct[] {
  const links = text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  if (!items.length || links.length !== items.length) {
    throw new Error(
      `Cole exatamente ${items.length} links, um por linha, na ordem do lote.`,
    );
  }
  if (!confirmedOrder)
    throw new Error("Confirme que os links correspondem à ordem do lote.");
  if (new Set(links).size !== links.length)
    throw new Error("O retorno contém links repetidos.");
  return items.map((item, index) => {
    let url: URL;
    try {
      url = new URL(links[index]);
    } catch {
      throw new Error(`Link ${index + 1} inválido.`);
    }
    if (
      url.protocol !== "https:" ||
      !(url.hostname === "shein.com" || url.hostname.endsWith(".shein.com")) ||
      url.username ||
      url.password ||
      (url.port && url.port !== "443") ||
      links[index].length > 2048 ||
      /\s|[\u0000-\u001f]/.test(links[index])
    ) {
      throw new Error(`Link ${index + 1} deve ser uma URL HTTPS da SHEIN.`);
    }
    const returnedId = url.pathname.match(/-p-(\d+)\.html$/)?.[1];
    const originalId = item.product_url.match(/-p-(\d+)\.html$/)?.[1];
    if (returnedId && returnedId !== originalId)
      throw new Error(
        `O link ${index + 1} corresponde a outro produto. Confira a ordem.`,
      );
    return {
      ...item,
      affiliate_url: links[index],
      share_text:
        item.share_text && item.affiliate_url
          ? item.share_text.replaceAll(item.affiliate_url, links[index])
          : item.share_text,
      affiliate_generated_at:
        item.affiliate_url === links[index]
          ? item.affiliate_generated_at
          : undefined,
    };
  });
}
