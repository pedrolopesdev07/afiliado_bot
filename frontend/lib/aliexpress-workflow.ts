export type AliProduct = {
  product_url: string;
  title: string;
  image_url: string;
  price: string | null;
  affiliate_url?: string | null;
  affiliate_error?: string | null;
  excluded?: boolean;
};

export function productIssues(item: AliProduct): string[] {
  if (item.excluded) return [];
  const issues = [];
  if (!item.title.trim() || /^Produto \d+$/.test(item.title.trim()))
    issues.push("nome");
  if (!item.image_url.trim()) issues.push("imagem");
  if (
    !item.price ||
    !/^\d+(?:\.\d{1,2})?$/.test(item.price) ||
    Number(item.price) <= 0 ||
    Number(item.price) > 9999999999.99
  )
    issues.push("preço");
  return issues;
}

export function readyProducts(items: AliProduct[]) {
  return items.filter(
    (item) =>
      !item.excluded &&
      !item.affiliate_error &&
      item.affiliate_url &&
      !productIssues(item).length,
  );
}
