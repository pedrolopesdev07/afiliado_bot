import http from "node:http";
import {timingSafeEqual, randomUUID} from "node:crypto";
import {readdir} from "node:fs/promises";
import {resolve} from "node:path";
import baileys, {BufferJSON, DisconnectReason, fetchLatestBaileysVersion, initAuthCreds, proto, WAMessageStubType} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";
import {encryptedStore} from "./storage.mjs";
import {downloadImage} from "./download-image.mjs";
import {offerMessage} from "./offer-message.mjs";
import {deliveryGroup} from "./delivery-group.mjs";
import {groupWelcome} from "./group-welcome.mjs";
import {futureEntries} from "./future-entries.mjs";

const makeWASocket = typeof baileys === "function" ? baileys : baileys.default;
const token = process.env.WHATSAPP_BRIDGE_TOKEN;
if (!token || token.length < 32) throw new Error("Configure WHATSAPP_BRIDGE_TOKEN (at least 32 characters)");
const backend = (process.env.BACKEND_URL || "http://backend:8000").replace(/\/$/, "");
const root = resolve(process.env.WHATSAPP_SESSION_PATH || "sessions");
const fileStore = encryptedStore(root, process.env.WHATSAPP_SESSION_ENCRYPTION_KEY, BufferJSON.replacer, BufferJSON.reviver);
let blobs = null, store = fileStore;
let storageReady = !process.env.WHATSAPP_DATABASE_URL;
const sessions = new Map(), starting = new Map();
const logger = pino({level: "silent"}); // Baileys events can contain sensitive session material.
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const version = await fetchLatestBaileysVersion({timeout: 15000}).then(v => v.version).catch(() => undefined);
const view = s => ({status: s?.status || "disconnected", qr: s?.qr || null, phone: s?.phone || null,
                   connection_error_code: s?.errorCode || null});

async function open(id, explicit = false) {
  if (starting.has(id)) return starting.get(id);
  const task = create(id, explicit);
  starting.set(id, task);
  try { return await task; } finally { starting.delete(id); }
}
async function create(id, explicit) {
  const previous = sessions.get(id);
  if (previous && ["connected", "connecting", "qr"].includes(previous.status)) return previous;
  let data = await store.read(id);
  if (data?.disabled && !explicit) return null;
  if (!data || data.disabled) data = {creds: initAuthCreds(), keys: {}};
  const persist = () => store.write(id, data);
  const auth = {creds: data.creds, keys: {
    get: async (type, ids) => Object.fromEntries(ids.map(key => {
      let value = data.keys[`${type}:${key}`];
      if (value && type === "app-state-sync-key") value = proto.Message.AppStateSyncKeyData.fromObject(value);
      return [key, value];
    })),
    set: async changes => {
      for (const [type, values] of Object.entries(changes)) for (const [key, value] of Object.entries(values)) {
        if (value == null) delete data.keys[`${type}:${key}`]; else data.keys[`${type}:${key}`] = value;
      }
      await persist();
    },
  }};
  const state = {status: "connecting", qr: null, phone: null, stopped: false, busy: false,
                 attempts: await store.read(`${id}-attempts`) || {}};
  sessions.set(id, state);
  const socket = makeWASocket({auth, logger, ...(version ? {version} : {}), printQRInTerminal: false, markOnlineOnConnect: false,
    syncFullHistory: false, shouldSyncHistoryMessage: () => false});
  state.socket = socket;
  const knownGroups = new Set(data.welcomeGroupIds || []);
  const rememberGroup = groupId => {
    if (!/^[0-9-]+@g\.us$/.test(groupId || "") || knownGroups.has(groupId)) return;
    knownGroups.add(groupId);
    data.welcomeGroupIds = [...knownGroups];
    void persist().catch(() => console.error("WhatsApp welcome: group discovery persistence failed"));
  };
  state.rememberGroup = rememberGroup;
  const isActive = () => sessions.get(id) === state && !state.stopped && state.status === "connected";
  const entries = futureEntries(socket);
  let entriesReady = false;
  let selectedGroups = new Set();
  async function loadSelectedGroups() {
    const response = await fetch(`${backend}/api/v1/whatsapp/internal/welcome-groups/${id}`, {
      headers: {Authorization: `Bearer ${token}`},
      signal: AbortSignal.timeout(10000),
    });
    if (!response.ok) throw new Error(`Welcome selection unavailable (${response.status})`);
    const result = await response.json();
    if (!Array.isArray(result.group_ids)) throw new Error("Invalid welcome selection");
    selectedGroups = new Set(result.group_ids);
    return selectedGroups;
  }
  const welcome = groupWelcome(socket, {
    isActive,
    isSelected: async groupId => (await loadSelectedGroups()).has(groupId),
    onJoin: async groupId => {
      const response = await fetch(`${backend}/api/v1/whatsapp/internal/member-joined`, {
        method: "POST",
        headers: {"Content-Type": "application/json", Authorization: `Bearer ${token}`},
        body: JSON.stringify({account_id: id, group_id: groupId, event_id: randomUUID()}),
        signal: AbortSignal.timeout(45000),
      });
      if (!response.ok) throw new Error(`Join offer callback failed (${response.status})`);
    },
    onResult: result => console.info(`WhatsApp welcome: ${result}`),
    onError: error => console.error("WhatsApp welcome: failed", Number(error?.output?.statusCode) || "unknown"),
  });
  socket.ev.on("group-participants.update", update => {
    rememberGroup(update.id);
    void handleFutureEntry(update);
  });
  async function handleFutureEntry(update) {
    if (!isActive() || !entriesReady) return;
    try {
      if (!selectedGroups.has(update.id)) return;
      const accepted = await entries.accept(update);
      if (accepted && isActive()) await welcome(accepted);
    } catch { console.error("WhatsApp welcome: entry verification unavailable"); }
  }
  const joinStubs = new Set(["GROUP_PARTICIPANT_ADD", "GROUP_PARTICIPANT_INVITE",
    "GROUP_PARTICIPANT_ADD_REQUEST_JOIN", "GROUP_PARTICIPANT_ACCEPT",
    "GROUP_PARTICIPANT_LINKED_GROUP_JOIN", "GROUP_PARTICIPANT_JOINED_GROUP_AND_PARENT_GROUP"]
    .map(name => WAMessageStubType[name]).filter(value => value !== undefined));
  socket.ev.on("messages.upsert", ({messages, type}) => {
    for (const message of messages) {
      rememberGroup(message.key?.remoteJid);
      if (type === "notify" && joinStubs.has(message.messageStubType)) {
        if (message.messageTimestamp == null) continue;
        void handleFutureEntry({id: message.key?.remoteJid, action: "add",
          timestamp: Number(message.messageTimestamp), participants: message.messageStubParameters || []});
      }
    }
  });
  socket.ev.on("groups.update", groups => {
    for (const group of groups) rememberGroup(group.id);
  });
  // Only selected offer destinations seed baselines; existing members are never greeted.
  let membershipCheck;
  const checkMembership = () => {
    if (!isActive()) return Promise.resolve();
    if (membershipCheck) return membershipCheck;
    membershipCheck = loadSelectedGroups().then(async groups => {
      await entries.prime(groups);
      entriesReady = true;
      console.info(`WhatsApp welcome: baselines-ready selected-groups=${groups.size}`);
      return {checked: groups.size};
    }).catch(() => {
      selectedGroups = new Set();
      console.error("WhatsApp welcome: selected groups unavailable");
    }).finally(() => { membershipCheck = null; });
    return membershipCheck;
  };
  state.checkMembership = checkMembership;
  const membershipTimer = setInterval(() => {
    if (sessions.get(id) !== state || state.stopped) clearInterval(membershipTimer);
    else void checkMembership();
  }, 30_000);
  membershipTimer.unref();
  socket.ev.on("creds.update", () => { persist().catch(() => { state.status = "disconnected"; socket.end(undefined); }); });
  socket.ev.on("connection.update", update => {
    void (async () => {
      if (sessions.get(id) !== state || state.stopped) return;
      if (update.qr) { state.status = "qr"; state.qr = await QRCode.toDataURL(update.qr); }
      if (update.connection === "open") {
        state.status = "connected"; state.qr = null;
        state.phone = socket.user?.id?.split(":")[0]?.split("@")[0] || null;
        void checkMembership();
      }
      if (update.connection === "close") {
        clearInterval(membershipTimer);
        state.qr = null;
        const loggedOut = update.lastDisconnect?.error?.output?.statusCode === DisconnectReason.loggedOut;
        state.errorCode = update.lastDisconnect?.error?.output?.statusCode || null;
        state.status = loggedOut ? "logged_out" : "disconnected";
        if (loggedOut) { data = {disabled: true}; await persist(); }
        else if (!state.stopped) setTimeout(() => { if (!state.stopped) open(id).catch(() => {}); }, 5000);
      }
    })().catch(() => { state.status = "disconnected"; });
  });
  return state;
}

async function body(req) {
  const chunks = []; let size = 0;
  for await (const c of req) { size += c.length; if (size > 16384) throw new Error("Body too large"); chunks.push(c); }
  return JSON.parse(Buffer.concat(chunks).toString() || "{}");
}
function authorized(req) {
  const actual = Buffer.from(req.headers.authorization || ""), expected = Buffer.from(`Bearer ${token}`);
  return actual.length === expected.length && timingSafeEqual(actual, expected);
}
function reply(res, code, data) {
  res.writeHead(code, {"Content-Type": "application/json", "Cache-Control": "no-store"}); res.end(JSON.stringify(data));
}

const server = http.createServer(async (req, res) => {
  if (req.method === "GET" && req.url === "/health") return reply(res, 200, {status: storageReady ? "ok" : "starting"});
  if (!authorized(req)) return reply(res, 401, {error: "Unauthorized"});
  if (!storageReady) return reply(res, 503, {error: "Session storage starting"});
  const match = /^\/accounts\/([a-f0-9-]+)(?:\/(connect|disconnect|groups|send|watch-groups))?$/.exec(req.url || "");
  if (!match || !UUID.test(match[1])) return reply(res, 404, {error: "Not found"});
  const [, id, action] = match;
  try {
    let state = sessions.get(id);
    if (!action && req.method === "GET") return reply(res, 200, view(state));
    if (action === "watch-groups" && req.method === "POST") {
      if (state?.status !== "connected") return reply(res, 409, {error: "Not connected"});
      const input = await body(req);
      if (!Array.isArray(input.group_ids) || input.group_ids.length > 100 ||
          input.group_ids.some(groupId => typeof groupId !== "string" || !/^[0-9-]+@g\.us$/.test(groupId))) {
        return reply(res, 400, {error: "Invalid groups"});
      }
      for (const groupId of input.group_ids) state.rememberGroup(groupId);
      const result = await state.checkMembership();
      return reply(res, 200, {registered: input.group_ids.length, checked: result?.checked || 0});
    }
    if (action === "connect" && req.method === "POST") return reply(res, 200, view(await open(id, true)));
    if (action === "disconnect" && req.method === "POST") {
      if (state) { state.stopped = true; state.status = "disconnected"; state.qr = null; state.socket.end(undefined); }
      await store.write(id, {disabled: true});
      return reply(res, 200, {status: "disconnected"});
    }
    if (action === "groups" && req.method === "GET") {
      if (state?.status !== "connected") return reply(res, 409, {error: "Not connected"});
      const groups = await state.socket.groupFetchAllParticipating();
      return reply(res, 200, {groups: Object.values(groups).map(g => ({id: g.id, name: g.subject}))});
    }
    if (action === "send" && req.method === "POST") {
      const input = await body(req);
      if (!UUID.test(input.id || "") || !/^[0-9-]+@g\.us$/.test(input.group_id || "") ||
          typeof input.text !== "string" || input.text.length < 20 || [...input.text].length > 1024) return reply(res, 400, {error: "Invalid message"});
      if (input.typing_seconds !== undefined && (!Number.isInteger(input.typing_seconds) || input.typing_seconds < 0 || input.typing_seconds > 25)) return reply(res, 400, {error: "Invalid typing delay"});
      let content;
      try { content = offerMessage(input); }
      catch { return reply(res, 400, {error: "Invalid image URL"}); }
      if (state?.attempts[input.id]) return reply(res, 200, state.attempts[input.id]);
      if (state?.status !== "connected" || state.busy) return reply(res, 200, {status: "rejected"});
      state.busy = true;
      try {
        try {
          if (!await deliveryGroup(state.socket, input.group_id)) return reply(res, 200, {status: "rejected"});
        } catch {
          // No reservation or send has occurred: safe to retry after a delay.
          return reply(res, 200, {status: "deferred"});
        }
        if (content.image) {
          try { content.image = await downloadImage(content.image.url); }
          catch { return reply(res, 400, {error: "Invalid or unavailable image"}); }
        }
        state.rememberGroup(input.group_id);
        // Durable reservation before crossing the delivery boundary.
        state.attempts[input.id] = {status: "unknown"};
        await store.write(`${id}-attempts`, state.attempts);
        try {
          if (input.typing_seconds) {
            try {
              await state.socket.presenceSubscribe(input.group_id);
              for (let remaining = input.typing_seconds; remaining > 0; remaining -= 5) {
                await state.socket.sendPresenceUpdate("composing", input.group_id);
                await new Promise(resolve => setTimeout(resolve, Math.min(remaining, 5) * 1000));
              }
            } finally {
              await state.socket.sendPresenceUpdate("paused", input.group_id).catch(() => {});
            }
          }
          const msg = await state.socket.sendMessage(input.group_id, content, {messageId: input.id.replaceAll("-", "").toUpperCase()});
          if (msg?.key?.id) state.attempts[input.id] = {status: "sent", message_id: msg.key.id};
          await store.write(`${id}-attempts`, state.attempts);
        } catch { /* Remains unknown; never retry here. */ }
        return reply(res, 200, state.attempts[input.id]);
      } finally { state.busy = false; }
    }
    return reply(res, 404, {error: "Not found"});
  } catch (error) {
    console.error("WhatsApp operation failed", action, error?.name,
      Number(error?.output?.statusCode) || "unknown", error?.stack?.split("\n").slice(1, 3).join("\n"));
    return reply(res, 503, {error: "WhatsApp operation unavailable"});
  }
});
server.listen(Number(process.env.PORT || 3100), "0.0.0.0");
async function initializeStorage() {
  if (process.env.WHATSAPP_DATABASE_URL) {
    blobs = await (await import("./postgres-store.mjs")).postgresBlobs(process.env.WHATSAPP_DATABASE_URL, root, fileStore);
    store = encryptedStore(root, process.env.WHATSAPP_SESSION_ENCRYPTION_KEY, BufferJSON.replacer, BufferJSON.reviver, blobs);
  }
  storageReady = true;
  const ids = blobs ? await blobs.ids() : (await readdir(root).catch(() => [])).map(filename => filename.replace(/\.enc$/, ""));
  for (const id of ids) {
    if (UUID.test(id)) open(id).catch(error => console.error("WhatsApp restore failed", error.name));
  }
}
initializeStorage().catch(error => {
  console.error("WhatsApp storage unavailable", error.name);
  process.exit(1);
});
async function shutdown() {
  storageReady = false;
  server.close();
  for (const state of sessions.values()) {
    state.stopped = true;
    state.socket?.end();
  }
  await store.flush();
  await blobs?.close();
  process.exit(0);
}
process.once("SIGTERM", shutdown);
process.once("SIGINT", shutdown);
