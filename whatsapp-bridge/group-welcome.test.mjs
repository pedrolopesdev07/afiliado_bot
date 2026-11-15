import test from "node:test";
import assert from "node:assert/strict";
import {groupWelcome, membershipWatcher} from "./group-welcome.mjs";

function setup() {
  const sent = [];
  const socket = {user: {id: "123:4@s.whatsapp.net", lid: "456@lid"},
    groupMetadata: async () => ({participants: [{id: "123@s.whatsapp.net", admin: "admin"},
      {id: "789@s.whatsapp.net"}, {id: "987@lid"}]}),
    sendMessage: async (...args) => { sent.push(args); }};
  return {sent, socket, handle: groupWelcome(socket, {isActive: () => true})};
}
const event = {id: "12345@g.us", action: "add", participants: ["789@s.whatsapp.net"]};

test("member entry requests one queued offer and duplicate notifications do not repeat it", async () => {
  const {socket} = setup();
  const groups = [];
  const handle = groupWelcome(socket, {isActive: () => true, onJoin: async id => groups.push(id)});
  await Promise.all([handle(event), handle(event)]);
  assert.deepEqual(groups, [event.id]);
  await handle({...event, action: "remove"});
  await handle(event);
  assert.deepEqual(groups, [event.id, event.id]);
});

test("ignores administrators, including phone and LID aliases", async () => {
  const {sent, socket} = setup();
  socket.groupMetadata = async () => ({participants: [{id: "987@lid", jid: "789@s.whatsapp.net", admin: "admin"}]});
  const handle = groupWelcome(socket, {isActive: () => true});
  await handle(event);
  await handle({...event, participants: ["987@lid"]});
  assert.equal(sent.length, 0);
});

test("phone and LID notifications welcome once and a later rejoin welcomes again", async () => {
  const {sent, socket} = setup();
  socket.groupMetadata = async () => ({participants: [{id: "123@s.whatsapp.net", admin: "admin"}, {id: "987@lid", jid: "789@s.whatsapp.net"}]});
  const handle = groupWelcome(socket, {isActive: () => true});
  await handle(event);
  await handle({...event, participants: ["987@lid"]});
  assert.equal(sent.length, 1);
  await handle({...event, action: "remove", participants: ["987@lid"]});
  await handle(event);
  assert.equal(sent.length, 2);
});

test("membership checks use individual groups when WhatsApp rejects all-groups query", async () => {
  const {sent, socket, handle} = setup();
  let members = [{id: "123@s.whatsapp.net", admin: "admin"}];
  socket.groupFetchAllParticipating = async () => { throw new Error("server 500"); };
  socket.groupMetadata = async id => ({id, participants: members});
  const check = membershipWatcher(socket, handle, () => true, () => {}, () => [event.id]);
  await check();
  assert.equal(sent.length, 0);
  members = [...members, {id: "789@s.whatsapp.net"}];
  await check();
  assert.equal(sent.length, 1);
});

test("does not send without group permission or when roles cannot be verified", async () => {
  const {sent, socket} = setup();
  socket.groupMetadata = async () => ({announce: true, participants: [{id: "123@s.whatsapp.net"}]});
  await groupWelcome(socket, {isActive: () => true})(event);
  socket.groupMetadata = async () => { throw new Error("metadata unavailable"); };
  await groupWelcome(socket, {isActive: () => true})(event);
  assert.equal(sent.length, 0);
});

test("membership fallback skips existing members and deduplicates event delivery", async () => {
  const {sent, socket, handle} = setup();
  let members = ["123@s.whatsapp.net"];
  socket.groupFetchAllParticipating = async () => ({group: {id: event.id, participants: members.map(id => ({id}))}});
  const check = membershipWatcher(socket, handle, () => true);
  await check();
  assert.equal(sent.length, 0);
  members.push(...event.participants);
  await handle(event);
  await check();
  assert.equal(sent.length, 1);
  members.push("987@lid");
  await check();
  assert.equal(sent.length, 2);
  await check();
  assert.equal(sent.length, 2);
});

test("welcomes new members in the group with a real mention, including LIDs", async () => {
  const {sent, handle} = setup();
  await handle({...event, participants: [...event.participants, "987@lid"]});
  assert.equal(sent.length, 2);
  assert.equal(sent[0][0], event.id);
  assert.deepEqual(sent[0][1].mentions, event.participants);
  assert.match(sent[0][1].text, /@789/);
  assert.deepEqual(sent[1][1].mentions, ["987@lid"]);
});

test("ignores duplicate concurrent notifications but welcomes again after rejoining", async () => {
  const {sent, handle} = setup();
  await Promise.all([handle(event), handle(event)]);
  assert.equal(sent.length, 1);
  await handle({...event, action: "remove"});
  await handle(event);
  assert.equal(sent.length, 2);
});

test("ignores self, promotions, invalid destinations and inactive connections", async () => {
  const {sent, socket, handle} = setup();
  await handle({...event, participants: [socket.user.id, socket.user.lid]});
  await handle({...event, action: "promote"});
  await handle({...event, id: "789@s.whatsapp.net"});
  await groupWelcome(socket, {isActive: () => false})(event);
  assert.equal(sent.length, 0);
});

test("delivery failure does not block other members or retry uncertain delivery", async () => {
  const {sent, socket} = setup();
  socket.sendMessage = async (...args) => { sent.push(args); throw new Error("network"); };
  let errors = 0;
  const handle = groupWelcome(socket, {isActive: () => true, onError: () => { errors++; }});
  await handle({...event, participants: [...event.participants, "987@lid"]});
  await handle(event);
  assert.equal(sent.length, 2);
  assert.equal(errors, 2);
});

test("only selected groups receive welcomes and callbacks, and deselection stops delivery", async () => {
  const {sent, socket} = setup();
  let selected = false;
  let joins = 0;
  const handle = groupWelcome(socket, {isActive: () => true,
    isSelected: async () => selected, onJoin: async () => { joins++; }});
  await handle(event);
  assert.equal(sent.length, 0);
  assert.equal(joins, 0);
  selected = true;
  await handle(event);
  assert.equal(sent.length, 1);
  await handle({...event, action: "remove"});
  selected = false;
  await handle(event);
  assert.equal(sent.length, 1);
  assert.equal(joins, 1);
});

test("bot must be admin even when all members may write", async () => {
  const {sent, socket} = setup();
  socket.groupMetadata = async () => ({announce: false,
    participants: [{id: "123@s.whatsapp.net"}, {id: "789@s.whatsapp.net"}]});
  await groupWelcome(socket, {isActive: () => true})(event);
  assert.equal(sent.length, 0);
});

test("welcome is delivered before requesting an offer", async () => {
  const {sent, socket} = setup();
  await groupWelcome(socket, {isActive: () => true,
    onJoin: async () => { assert.equal(sent.length, 1); }})(event);
  assert.equal(sent.length, 1);
});
