import {test} from "node:test";
import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {encryptedStore} from "./storage.mjs";
import {postgresBlobs} from "./postgres-store.mjs";

test("restore encrypted sessions and deny a second live bridge", {skip: !process.env.INFRA_TEST_PG_URL}, async () => {
  const url = process.env.INFRA_TEST_PG_URL;
  assert.match(new URL(url).pathname, /^\/infra_test_/);
  const root = await mkdtemp(join(tmpdir(),"bridge-db-"));
  const key = "cd".repeat(32), id = "db000000-0000-0000-0000-000000000001";
  const legacy = encryptedStore(root,key);
  let blobs;
  try {
    await legacy.write(id,{session:"legacy"});
    blobs = await postgresBlobs(url,root,legacy);
    const shared = encryptedStore(root,key,undefined,undefined,blobs);
    assert.deepEqual(await shared.read(id),{session:"legacy"});
    assert.ok((await blobs.ids()).includes(id));
    await assert.rejects(postgresBlobs(url,root,legacy),/Another WhatsApp bridge/);
    await shared.write(id+"-attempts",{message:"unknown"});
    assert.ok(!(await blobs.read(id+"-attempts")).includes(Buffer.from("unknown")));
    await blobs.close();
    blobs = await postgresBlobs(url,root,legacy);
    assert.deepEqual(await encryptedStore(root,key,undefined,undefined,blobs).read(id+"-attempts"),{message:"unknown"});
  } finally {
    await blobs?.close();
    await rm(root,{recursive:true,force:true});
  }
});
