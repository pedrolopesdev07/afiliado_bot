import {test} from "node:test";
import assert from "node:assert/strict";
import {mkdtemp, readFile, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {encryptedStore} from "./storage.mjs";

test("session storage encrypts, serializes concurrent writes and rejects a wrong key", async () => {
  const root = await mkdtemp(join(tmpdir(), "ofertabot-storage-"));
  try {
    const id = "12345678-1234-1234-1234-123456789abc";
    const store = encryptedStore(root, "ab".repeat(32));
    assert.equal(await store.read(id), null);
    await Promise.all([store.write(id, {secret: "first"}), store.write(id, {secret: "private-session"})]);
    assert.deepEqual(await store.read(id), {secret: "private-session"});
    assert.ok(!(await readFile(join(root, id + ".enc"))).includes(Buffer.from("private-session")));
    await assert.rejects(encryptedStore(root, "cd".repeat(32)).read(id));
    await assert.rejects(store.read("../../outside"));
  } finally { await rm(root, {recursive: true}); }
});
