import {test} from "node:test";
import assert from "node:assert/strict";
import {offerMessage} from "./offer-message.mjs";

test("offer image and full copy are sent together as one message", () => {
  assert.deepEqual(offerMessage({image_url: "https://example.com/product.jpg", text: "Oferta\nR$ 99\nhttps://example.com/affiliate"}), {
    image: {url: "https://example.com/product.jpg"}, caption: "Oferta\nR$ 99\nhttps://example.com/affiliate",
  });
});
test("offers without an image retain text delivery", () => {
  assert.deepEqual(offerMessage({image_url: null, text: "Oferta"}), {text: "Oferta"});
});
test("invalid and local file URLs are rejected", () => {
  for (const image_url of ["file:///secret", "invalid", "https://user:password@example.com/a.jpg"]) {
    assert.throws(() => offerMessage({image_url, text: "Oferta"}));
  }
});
