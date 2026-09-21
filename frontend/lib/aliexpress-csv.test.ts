import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  new URL("../../extensions/mercado-livre/csv.js", import.meta.url),
  "utf8",
);
const { productsCsv, linksCsv } = new Function(
  `${source.replaceAll("export function", "function")}; return { productsCsv, linksCsv };`,
)();
const product = {
  product_url: "https://www.aliexpress.com/item/100000.html",
  title: 'Fone, "Bluetooth"',
  image_url: "https://ae01.alicdn.com/test.jpg",
  price: "12.90",
};

describe("AliExpress CSV exports", () => {
  it("includes all captured fields with CSV quoting and BRL", () => {
    expect(productsCsv([product])).toBe(
      '\ufeff"product_url","title","image_url","price","currency"\r\n"https://www.aliexpress.com/item/100000.html","Fone, ""Bluetooth""","https://ae01.alicdn.com/test.jpg","12.90","BRL"\r\n',
    );
  });
  it("preserves the portal's original single-column format", () => {
    expect(linksCsv([product.product_url])).toBe(
      `"${product.product_url}"\r\n`,
    );
  });
  it("leaves missing fields empty and neutralizes spreadsheet formulas", () => {
    expect(
      productsCsv([
        { ...product, title: '=HYPERLINK("x")', price: null, image_url: "" },
      ]),
    ).toContain('"\'=HYPERLINK(""x"")","","","BRL"');
  });
  it("rejects invalid prices and over-limit selections", () => {
    for (const price of ["0", "NaN", "12,90", "-1"])
      expect(() => productsCsv([{ ...product, price }])).toThrow();
    expect(() => productsCsv([])).toThrow();
    expect(() => productsCsv(Array(151).fill(product))).toThrow();
  });
});
