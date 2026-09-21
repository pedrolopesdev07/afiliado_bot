import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";

const source = readFileSync(new URL("../../extensions/mercado-livre/aliexpress-collector.js", import.meta.url), "utf8");
function collect(price: string, image = "https://ae01.alicdn.com/product.jpg", fallback?: {text: string; excluded?: boolean}[]) {
  const img = {
    alt: "Relógio", currentSrc: "data:image/gif;base64,placeholder",
    getAttribute: (key: string) => key === "data-lazy-src" ? image : null,
  };
  const root = {
    querySelector: (selector: string) => selector === "img" ? img : {textContent: "Relógio"},
    querySelectorAll: (selector: string) => selector === "img" ? [img]
      : fallback ? (selector === "[class*='price' i], span, div"
        ? fallback.map(node => ({textContent: node.text, closest: () => node.excluded ? {} : null})) : [])
      : [{textContent: price, closest: () => null}],
  };
  const anchor = {
    href: "https://pt.aliexpress.com/item/123456.html", getClientRects: () => [1],
    closest: (selector: string) => selector.includes("aria-hidden") ? null : root,
  };
  const doc = {querySelectorAll: () => [anchor]};
  const location = {hostname: "pt.aliexpress.com", protocol: "https:", href: "https://pt.aliexpress.com/w/wholesale-watch.html"};
  return new Function("document", "location", `${source.replace("export function", "function")}; return collectAliExpressProducts();`)(doc, location).items[0];
}

describe("AliExpress browser capture", () => {
  it("reads a price followed immediately by a percentage discount", () => {
    expect(collect("R$28,19-6%").price).toBe("28.19");
    expect(collect("R$23,42-54%").price).toBe("23.42");
  });
  it("finds an isolated amount in an unfamiliar layout and ignores old prices", () => {
    expect(collect("", undefined, [
      {text: "Tripé 103K+ vendidosR$28,19-6%"},
      {text: "R$28,19-6%"},
      {text: "R$28,19"},
      {text: "R$29,99", excluded: true},
    ]).price).toBe("28.19");
  });
  it("does not infer a price from a whole card or ambiguous amounts", () => {
    for (const values of [
      ["Tripé 103K+ vendidosR$28,19-6%"],
      ["R$28,19", "R$35,00"],
      ["3 x R$12,90"],
      ["R$12,90 - R$20,90"],
      ["US $12.90"],
    ]) expect(collect("", undefined, values.map(text => ({text}))).price).toBeNull();
  });
  it.each([["R$ 1.234,56", "1234.56"], ["R$ 12.90", "12.90"], ["R$ 99", "99.00"], ["BRL 12,90", "12.90"]])("reads %s", (input, expected) => {
    expect(collect(input).price).toBe(expected);
  });
  it("keeps foreign currencies and ambiguous prices for manual review", () => {
    expect(collect("US $12.90").price).toBeNull();
    expect(collect("R$ 12,345").price).toBeNull();
    expect(collect("R$ 12,90 - R$ 20,90").price).toBeNull();
    expect(collect("3 x R$ 12,90").price).toBeNull();
  });
  it("uses a lazy image instead of its placeholder and rejects external hosts", () => {
    expect(collect("R$ 12,90").image_url).toBe("https://ae01.alicdn.com/product.jpg");
    expect(collect("R$ 12,90", "https://alicdn.com.evil.test/image.jpg").image_url).toBe("");
  });
});
