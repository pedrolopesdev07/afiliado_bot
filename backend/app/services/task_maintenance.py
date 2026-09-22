"""Inspect and compact periodic checks without touching publication data."""
TASKS = ("app.worker.automation_tick", "app.worker.whatsapp_tick")
# Atomic with respect to producers/consumers. Keep the newest check of each type.
COMPACT = """
local counts = {0, 0}
local removed = 0
local rows = redis.call('LRANGE', KEYS[1], 0, 9999)
for _, raw in ipairs(rows) do
  local ok, msg = pcall(cjson.decode, raw)
  if ok and type(msg) == 'table' and type(msg.headers) == 'table' then
    for i = 1, 2 do
      if msg.headers.task == ARGV[i] then
        counts[i] = counts[i] + 1
        if ARGV[3] == 'clean' and counts[i] > 1 then
          removed = removed + redis.call('LREM', KEYS[1], -1, raw)
        end
      end
    end
  end
end
return {counts[1], counts[2], removed, redis.call('LLEN', KEYS[1])}
"""


async def inspect_tasks(client, clean=False):
    automation, whatsapp, removed, total = await client.eval(
        COMPACT, 1, "celery", *TASKS, "clean" if clean else "inspect")
    return {"automation": automation, "whatsapp": whatsapp, "removed": removed,
            "total": total, "scan_limit": 10000}
