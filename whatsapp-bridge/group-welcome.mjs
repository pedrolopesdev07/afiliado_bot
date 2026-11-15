import {areJidsSameUser, jidNormalizedUser} from "@whiskeysockets/baileys";

export function groupWelcome(socket, {isActive, isSelected = async () => true, onError = () => {}, onResult = () => {}, onJoin = async () => {}}) {
  // Serialize participant events so duplicate notifications cannot send twice.
  const welcomed = new Map();
  let pending = Promise.resolve();
  async function handle({id, action, participants = []}) {
    if (!isActive() || !/^[0-9-]+@g\.us$/.test(id || "")) return;
    if (action !== "add" && action !== "remove") return;
    if (action === "add" && !await isSelected(id)) {
      onResult("skipped-group-not-selected");
      return;
    }
    for (const participant of participants) {
      const raw = typeof participant === "string" ? participant : participant?.id;
      if (typeof raw !== "string" || !/^\d+(?::\d+)?@(s\.whatsapp\.net|lid)$/.test(raw)) continue;
      const jid = jidNormalizedUser(raw);
      const key = `${id}:${jid}`;
      if (action === "remove") {
        for (const [entry, record] of welcomed) {
          if (entry.startsWith(`${id}:`) && record.jids.has(jid)) welcomed.delete(entry);
        }
        continue;
      }
      if ([socket.user?.id, socket.user?.lid].some(self => self && areJidsSameUser(self, jid))) continue;
      const now = Date.now();
      for (const [entry, record] of welcomed) if (now - record.time > 300_000) welcomed.delete(entry);
      if ([...welcomed].some(([entry, record]) => entry.startsWith(`${id}:`) && record.jids.has(jid))) continue;
      if (!isActive()) return;
      // Query current roles: a join event alone does not include admin status.
      let metadata;
      try { metadata = await socket.groupMetadata(id); }
      catch (error) { onError(error); continue; }
      const aliases = member => [member?.id, member?.jid, member?.lid, member?.phoneNumber].filter(Boolean);
      const member = metadata.participants.find(p => aliases(p).some(alias => areJidsSameUser(alias, jid)));
      if (!member) { onResult("skipped-not-member"); continue; }
      const memberJids = new Set(aliases(member).map(jidNormalizedUser));
      memberJids.add(jid);
      if ([...welcomed].some(([entry, record]) => entry.startsWith(`${id}:`) &&
          [...memberJids].some(alias => record.jids.has(alias)))) continue;
      if (member?.admin === "admin" || member?.admin === "superadmin") {
        welcomed.set(key, {time: now, jids: memberJids});
        await onJoin(id).catch(onError);
        onResult("skipped-admin");
        continue;
      }
      const self = metadata.participants.find(p => aliases(p).some(alias =>
        [socket.user?.id, socket.user?.lid].some(own => own && areJidsSameUser(alias, own))));
      if (self?.admin !== "admin" && self?.admin !== "superadmin") {
        onResult("skipped-bot-not-admin");
        continue;
      }
      if (!isActive()) return;
      // Reserve before delivery: an ambiguous network failure must not duplicate a welcome.
      welcomed.set(key, {time: now, jids: memberJids});
      onResult("detected");
      await socket.sendMessage(id, {
        text: `🎉 Boas-vindas, @${jid.split("@")[0]}! Que bom ter você aqui! 😊 Aqui compartilhamos ofertas e cupons; é só clicar nos links para conferir. Aproveite e boas compras! 🛍️`,
        mentions: [jid],
      }).then(() => onResult("sent")).catch(onError);
      await onJoin(id).catch(onError);
    }
  }
  return update => {
    pending = pending.then(() => handle(update)).catch(onError);
    return pending;
  };
}

// Keep a baseline without greeting existing members. This covers missing join events.
export function membershipWatcher(socket, welcome, isActive, onError = () => {}, knownGroups = () => []) {
  let previous;
  let running = false;
  return async () => {
    if (running || !isActive()) return;
    running = true;
    try {
      let groups;
      let partial = false;
      try { groups = await socket.groupFetchAllParticipating(); }
      catch (error) {
        // WhatsApp can reject the all-groups query while individual queries work.
        const ids = [...knownGroups()];
        if (!ids.length) throw error;
        partial = true;
        groups = {};
        for (const id of ids) {
          if (!isActive()) return;
          try { groups[id] = await socket.groupMetadata(id); }
          catch (groupError) { onError(groupError); }
        }
      }
      if (!isActive()) return;
      const current = new Map(Object.values(groups).map(group => [group.id,
        new Set((group.participants || []).map(p => jidNormalizedUser(typeof p === "string" ? p : p.id)).filter(Boolean))]));
      if (previous) for (const [id, members] of current) {
        const before = previous.get(id);
        if (!before) continue;
        const removed = [...before].filter(jid => !members.has(jid));
        const added = [...members].filter(jid => !before.has(jid));
        if (removed.length) await welcome({id, action: "remove", participants: removed});
        if (added.length) await welcome({id, action: "add", participants: added});
      }
      previous = partial ? new Map([...(previous || []), ...current]) : current;
      return {checked: current.size};
    } catch (error) { onError(error); }
    finally { running = false; }
  };
}
