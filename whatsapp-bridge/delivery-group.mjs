// Check only the destination: the all-groups endpoint can fail independently.
export async function deliveryGroup(socket, groupId) {
  const group = await socket.groupMetadata(groupId);
  return group?.id === groupId;
}
