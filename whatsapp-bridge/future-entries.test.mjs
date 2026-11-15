import test from "node:test";
import assert from "node:assert/strict";
import {futureEntries} from "./future-entries.mjs";

const id = "123@g.us";
const event = jid => ({id, action: "add", participants: [jid]});

test("existing members and old delayed notifications never trigger welcome", async () => {
  let members = [{id: "1@lid", phoneNumber: "11@s.whatsapp.net"}];
  const gate = futureEntries({groupMetadata: async () => ({participants: members})}, 200_000);
  await gate.prime([id]);
  assert.equal(await gate.accept(event("11@s.whatsapp.net")), null);
  members.push({id: "22@s.whatsapp.net"});
  assert.equal(await gate.accept({...event("22@s.whatsapp.net"), timestamp: 199}), null);
  assert.deepEqual((await gate.accept({...event("22@s.whatsapp.net"), timestamp: 201})).participants, ["22@s.whatsapp.net"]);
  assert.equal(await gate.accept(event("22@s.whatsapp.net")), null);
});

test("first successful snapshot after failure only seeds existing members", async () => {
  let fail = true;
  const gate = futureEntries({groupMetadata: async () => {
    if (fail) throw new Error("500");
    return {participants: [{id: "11@s.whatsapp.net"}]};
  }});
  await gate.prime([id]);
  fail = false;
  assert.equal(await gate.accept(event("11@s.whatsapp.net")), null);
  assert.equal(await gate.accept(event("11@s.whatsapp.net")), null);
});

test("a departure allows a future rejoin, while reconnect never greets existing members", async () => {
  const socket = {groupMetadata: async () => ({participants: [{id: "11@s.whatsapp.net"}]})};
  const gate = futureEntries(socket);
  await gate.prime([id]);
  await gate.accept({...event("11@s.whatsapp.net"), action: "remove"});
  assert.ok(await gate.accept(event("11@s.whatsapp.net")));
  const reconnected = futureEntries(socket);
  await reconnected.prime([id]);
  assert.equal(await reconnected.accept(event("11@s.whatsapp.net")), null);
});
