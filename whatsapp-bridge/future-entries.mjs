import {jidNormalizedUser} from "@whiskeysockets/baileys";

const aliases = member => (typeof member === "string" ? [member] :
  [member?.id, member?.jid, member?.lid, member?.phoneNumber])
  .filter(Boolean).map(jidNormalizedUser);

// A fresh snapshot is a baseline, never evidence that someone just joined.
export function futureEntries(socket, startedAt = Date.now()) {
  const groups = new Map();
  function remember(known, values) {
    const record = new Set(values);
    for (const value of values) known.set(value, record);
  }
  return {
    async prime(ids) {
      for (const id of ids) {
        if (groups.has(id)) continue;
        try {
          const metadata = await socket.groupMetadata(id);
          const known = new Map();
          for (const member of metadata.participants || []) remember(known, aliases(member));
          groups.set(id, known);
        } catch { /* Without a baseline the first event is also baseline-only. */ }
      }
    },
    async accept(update) {
      if (update.timestamp != null && Number(update.timestamp) < Math.floor(startedAt / 1000)) return null;
      if (!groups.has(update.id)) {
        await this.prime([update.id]);
        return null;
      }
      const known = groups.get(update.id);
      if (update.action === "remove") {
        for (const member of update.participants || []) {
          for (const alias of aliases(member)) {
            for (const value of known.get(alias) || [alias]) known.delete(value);
          }
        }
        return update;
      }
      if (update.action !== "add") return null;
      const metadata = await socket.groupMetadata(update.id);
      const participants = [];
      for (const member of update.participants || []) {
        const values = aliases(member);
        const current = (metadata.participants || []).find(candidate =>
          aliases(candidate).some(value => values.includes(value)));
        if (!current) continue;
        const all = aliases(current);
        if (all.some(value => known.has(value))) continue;
        remember(known, all);
        participants.push(member);
      }
      return participants.length ? {...update, participants} : null;
    },
  };
}
