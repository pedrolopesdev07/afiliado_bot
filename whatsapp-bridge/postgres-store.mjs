import {Client} from "pg";
import {readFile, readdir} from "node:fs/promises";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {setTimeout as delay} from "node:timers/promises";

const fileName = /^[a-f0-9-]{36}(?:-attempts)?\.enc$/i;

export async function postgresBlobs(connectionString, root, legacyStore) {
  // Requires a direct connection or session pooler to retain the advisory lock.
  const ssl = process.env.APP_ENV === "production"
    ? {ca: await readFile(fileURLToPath(new URL("./supabase-ca.crt", import.meta.url))), rejectUnauthorized: true}
    : undefined;
  const client = new Client({connectionString, ssl, connectionTimeoutMillis: 15000, keepAlive: true});
  client.on("error", () => { console.error("WhatsApp database connection lost"); process.exit(1); });
  await client.connect();
  while (true) {
    const {rows} = await client.query("SELECT pg_try_advisory_lock(724653902) AS acquired");
    if (rows[0].acquired) break;
    if (process.env.APP_ENV !== "production") {
      await client.end();
      throw new Error("Another WhatsApp bridge owns the shared database");
    }
    await delay(3000);
  }
  // Import all legacy records atomically. Existing database records are authoritative.
  const files = await readdir(root).catch(e => { if (e.code === "ENOENT") return []; throw e; });
  await client.query("BEGIN");
  try {
    for (const file of files.filter(f => fileName.test(f))) {
      const id = file.slice(0,-4);
      await legacyStore.read(id); // Verify the key before importing ciphertext.
      await client.query("INSERT INTO ofertabot_whatsapp.bridge_store(id,ciphertext) VALUES ($1,$2) ON CONFLICT DO NOTHING",
                         [id,await readFile(join(root,file))]);
    }
    await client.query("COMMIT");
  } catch (error) {
    await client.query("ROLLBACK");
    await client.end();
    throw error;
  }
  return {
    async close() {
      try { await client.query("SELECT pg_advisory_unlock(724653902)"); }
      finally { await client.end(); }
    },
    async ids() { return (await client.query("SELECT id FROM ofertabot_whatsapp.bridge_store")).rows.map(r=>r.id); },
    async read(id) { return (await client.query("SELECT ciphertext FROM ofertabot_whatsapp.bridge_store WHERE id=$1",[id])).rows[0]?.ciphertext; },
    async write(id,bytes) {
      await client.query("INSERT INTO ofertabot_whatsapp.bridge_store(id,ciphertext) VALUES ($1,$2) ON CONFLICT(id) DO UPDATE SET ciphertext=excluded.ciphertext",[id,bytes]);
    },
  };
}
