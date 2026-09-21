import { describe, expect, it } from "vitest";
import { productIssues, readyProducts } from "./aliexpress-workflow";

const product = {
  product_url: "https://www.aliexpress.com/item/100000.html",
  title: "Fone",
  image_url: "https://ae01.alicdn.com/test.jpg",
  price: "12.90",
  affiliate_url: "https://s.click.aliexpress.com/e/_test",
};
describe("AliExpress review gates", () => {
  it("requires product details before confirmation", () => {
    expect(productIssues(product)).toEqual([]);
    expect(
      productIssues({
        ...product,
        title: "Produto 100000",
        image_url: "",
        price: null,
      }),
    ).toEqual(["nome", "imagem", "preço"]);
    for (const price of ["NaN", "0", "-1", "12,90", "12.345", "10000000000.00"])
      expect(productIssues({ ...product, price })).toContain("preço");
  });
  it("never generates offers for excluded, failed, unlinked or incomplete products", () => {
    expect(
      readyProducts([
        product,
        { ...product, excluded: true },
        { ...product, affiliate_error: "Not eligible" },
        { ...product, affiliate_url: null },
        { ...product, price: null },
      ]),
    ).toEqual([product]);
  });
});
