import {createCipheriv, createDecipheriv, randomBytes} from "node:crypto";
import {mkdir, readFile, rename, writeFile} from "node:fs/promises";
import {join} from "node:path";

export function encryptedStore(root, key, replacer, reviver) {
  if (!/^[a-f0-9]{64}$/i.test(key || "")) throw new Error("WHATSAPP_SESSION_ENCRYPTION_KEY must contain 64 hex characters");
  const secret = Buffer.from(key, "hex");
  const pending = new Map();
  function path(id) {
    if (!/^[a-f0-9-]{36}(?:-attempts)?$/i.test(id)) throw new Error("Invalid storage id");
    return join(root, `${id}.enc`);
  }
  return {
    async read(id) {
      await pending.get(id);
      let bytes;
      try { bytes = await readFile(path(id)); } catch (e) { if (e.code === "ENOENT") return null; throw e; }
      const decipher = createDecipheriv("aes-256-gcm", secret, bytes.subarray(0, 12));
      decipher.setAuthTag(bytes.subarray(12, 28));
      return JSON.parse(Buffer.concat([decipher.update(bytes.subarray(28)), decipher.final()]).toString(), reviver);
    },
    async write(id, value) {
      const data = JSON.stringify(value, replacer);
      const next = (pending.get(id) || Promise.resolve()).then(async () => {
        await mkdir(root, {recursive: true, mode: 0o700});
        const iv = randomBytes(12), cipher = createCipheriv("aes-256-gcm", secret, iv);
        const encrypted = Buffer.concat([cipher.update(data), cipher.final()]);
        const dest = path(id), tmp = `${dest}.tmp`;
        await writeFile(tmp, Buffer.concat([iv, cipher.getAuthTag(), encrypted]), {mode: 0o600});
        await rename(tmp, dest);
      });
      pending.set(id, next);
      await next;
    },
  };
}
