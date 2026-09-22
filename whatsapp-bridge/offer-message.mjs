export function offerMessage(input) {
  if (!input.image_url) return {text: input.text};
  const url = new URL(input.image_url);
  if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) {
    throw new Error("Invalid image URL");
  }
  return {image: {url: url.href}, caption: input.text};
}
