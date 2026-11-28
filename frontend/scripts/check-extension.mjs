import { readFile } from "node:fs/promises";

const archive = new URL("../public/extensions/ofertabot-mercado-livre.zip", import.meta.url);
const required = ["manifest.json", "popup.html", "popup.js", "popup.css", "collector.js", "shopee-collector.js", "aliexpress-collector.js", "shein-collector.js", "shein-earn.js", "csv.js"];
try {
  const zip = await readFile(archive);
  if (zip.readUInt32LE(0) !== 0x04034b50 || required.some(name => !zip.includes(Buffer.from(name)))) {
    throw new Error("Pacote incompleto");
  }
  console.log("Pacote da extensão disponível para download.");
} catch (cause) {
  throw new Error("Gere o ZIP antes do build: python extensions/package_extension.py (na raiz do projeto).", { cause });
}
