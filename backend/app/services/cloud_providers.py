"""Observe only operator-allowlisted machines. No adapter can provision a resource."""

import asyncio
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx


@dataclass
class Observation:
    state: str
    free: bool | None = None
    deadline: datetime | None = None
    cooldown: datetime | None = None


class InstaBox:
    def __init__(self):
        self.machine = os.environ["INSTABOX_MACHINE_ID"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", self.machine):
            raise ValueError("Invalid machine id")

    async def request(self, method, suffix="", key=None):
        headers = {"X-API-Key": os.environ["INSTABOX_API_KEY"]}
        if key:
            headers["Idempotency-Key"] = key
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.request(
                method,
                "https://api.instabox.sh/v1/machines/" + self.machine + suffix,
                headers=headers,
                json={} if method == "POST" else None,
            )
            response.raise_for_status()
            return response.json()

    async def observe(self):
        data = await self.request("GET")
        if data["id"] != self.machine:
            raise ValueError("Unexpected machine")
        start, minutes = data.get("runStartedAt"), data.get("maxRunMinutes")
        deadline = (
            datetime.fromisoformat(start) + timedelta(minutes=minutes)
            if start and minutes
            else None
        )
        cooldown = data.get("cooldownUntil")
        return Observation(
            data["state"].upper(),
            data.get("free") is True,
            deadline,
            datetime.fromisoformat(cooldown) if cooldown else None,
        )

    async def power(self, action, key):
        if action not in {"start", "stop"}:
            raise ValueError("Invalid action")
        if action == "start" and (await self.observe()).free is not True:
            raise ValueError("Free tier unverified")
        await self.request("POST", "/" + action, key)


class Oracle:
    """OCI SDK reads server-side config. OCI shape alone cannot establish account-wide free allowance."""

    def __init__(self):
        import oci

        self.id = os.environ["OCI_INSTANCE_ID"]
        self.client = oci.core.ComputeClient(oci.config.from_file(), timeout=(3, 5))

    async def observe(self):
        response = await asyncio.to_thread(self.client.get_instance, self.id)
        return Observation(response.data.lifecycle_state)

    async def power(self, action, key):
        if action != "stop":
            raise ValueError("Confirmar a elegibilidade e iniciar a Oracle pelo console")
        await asyncio.to_thread(self.client.instance_action, self.id, "SOFTSTOP")


ADAPTERS = {"instabox": InstaBox, "oracle": Oracle}
