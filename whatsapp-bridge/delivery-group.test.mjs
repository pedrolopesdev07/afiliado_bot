import {test} from "node:test";
import assert from "node:assert/strict";
import {deliveryGroup} from "./delivery-group.mjs";

test("delivery does not depend on the failing all-groups endpoint", async () => {
  const socket = {
    groupFetchAllParticipating: () => { throw new Error("500"); },
    groupMetadata: async id => ({id}),
  };
  assert.equal(await deliveryGroup(socket, "123@g.us"), true);
});

test("metadata failure remains visible before delivery", async () => {
  await assert.rejects(deliveryGroup({groupMetadata: async () => { throw new Error("500"); }}, "123@g.us"));
});
