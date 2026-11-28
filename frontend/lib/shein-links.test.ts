import { describe, expect, it } from "vitest";
import {
  returnedSheinLinks,
  withSheinOriginalPrice,
  type SheinProduct,
} from "./shein-links";

it("estimates missing originals, updates estimates and preserves direct prices", () => {
  const product = {
    price: "50",
    original_price: null,
    discount_percentage: 50,
  } as SheinProduct;
  expect(withSheinOriginalPrice(product).original_price).toBe("100.00");
  expect(
    withSheinOriginalPrice({
      ...product,
      price: "70.67",
      discount_percentage: 30,
    }).original_price,
  ).toBe("100.96");
  expect(
    withSheinOriginalPrice({ ...product, original_price: "120" })
      .original_price,
  ).toBe("120");
  expect(
    withSheinOriginalPrice({ ...withSheinOriginalPrice(product), price: "60" })
      .original_price,
  ).toBe("120.00");
  for (const discount_percentage of [0, 100, -1, NaN])
    expect(
      withSheinOriginalPrice({ ...product, discount_percentage })
        .original_price,
    ).toBeNull();
});

const products = [1, 2].map(
  (id) =>
    ({
      product_url: `https://br.shein.com/Produto-p-${id}.html`,
      title: `Produto ${id}`,
    }) as SheinProduct,
);

describe("SHEIN affiliate return", () => {
  it("updates a captured Ganhe message when returning a replacement affiliate link", () => {
    const oldLink = "https://onelink.shein.com/old";
    const product = {
      ...products[0],
      affiliate_url: oldLink,
      share_text: `Oferta\n${oldLink}`,
      affiliate_generated_at: "2026-11-17T10:00:00Z",
    };
    const [result] = returnedSheinLinks(
      [product],
      "https://onelink.shein.com/new",
      true,
    );
    expect(result.share_text).toBe("Oferta\nhttps://onelink.shein.com/new");
    expect(result.affiliate_generated_at).toBeUndefined();
    expect(product.share_text).toContain(oldLink);
  });
  it("keeps the frozen product order and metadata when matching shortened links", () => {
    const result = returnedSheinLinks(
      products,
      "https://onelink.shein.com/one\r\nhttps://onelink.shein.com/two",
      true,
    );
    expect(result.map((item) => item.affiliate_url)).toEqual([
      "https://onelink.shein.com/one",
      "https://onelink.shein.com/two",
    ]);
    expect(result.map((item) => item.title)).toEqual(
      products.map((item) => item.title),
    );
    expect(products[0].affiliate_url).toBeUndefined();
  });
  it("rejects incomplete, repeated, foreign and reordered returns", () => {
    for (const text of [
      "https://onelink.shein.com/one",
      "https://onelink.shein.com/one\nhttps://onelink.shein.com/one",
      "https://evil.test/one\nhttps://onelink.shein.com/two",
      "https://br.shein.com/Produto-p-2.html\nhttps://br.shein.com/Produto-p-1.html",
    ]) {
      expect(() => returnedSheinLinks(products, text, true)).toThrow();
    }
    expect(() =>
      returnedSheinLinks(
        products,
        "https://onelink.shein.com/one\nhttps://onelink.shein.com/two",
        false,
      ),
    ).toThrow(/Confirme/);
  });
});
