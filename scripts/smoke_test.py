"""End-to-end smoke test against a running stack (local or Docker).

It acts like the web console: signs in, starts a call to the first published agent of the
active organization (or SMOKE_AGENT, by name), joins the LiveKit room, sends text on
LiveKit's built-in `lk.chat` topic, reads the agent's `lk.transcription` stream, asks for the time
(tool call), says goodbye (end_call), then checks the stored call, recording and analysis via the
API. It uses your real STT/LLM/TTS providers, so it costs a few cents of provider usage.

Usage (from the repo root, with the stack running):
    SMOKE_EMAIL=you@example.com SMOKE_PASSWORD=... \
        uv run --project backend python scripts/smoke_test.py [--api http://127.0.0.1:8000]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

import httpx
from livekit import rtc

ORIGIN_DEFAULT = "http://localhost:3000"


class Room:
    def __init__(self) -> None:
        self.room = rtc.Room()
        self.agent_text: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.disconnected = asyncio.Event()
        self._new_text = asyncio.Event()
        self._readers: set[asyncio.Future[None]] = set()

        self.room.register_text_stream_handler("lk.transcription", self._on_transcription)
        self.room.on("data_received", self._on_data)
        self.room.on("disconnected", lambda *_: self.disconnected.set())

    def _on_transcription(self, reader: rtc.TextStreamReader, identity: str) -> None:
        async def read() -> None:
            text = await reader.read_all()
            if identity != self.room.local_participant.identity and text.strip():
                self.agent_text.append(text.strip())
                print(f"  agent: {text.strip()}")
                self._new_text.set()

        future = asyncio.ensure_future(read())
        self._readers.add(future)
        future.add_done_callback(self._readers.discard)

    def _on_data(self, packet: rtc.DataPacket) -> None:
        if packet.topic == "app.events":
            event = json.loads(packet.data)
            self.events.append(event)
            if event["type"] != "turn":
                print(f"  event: {event['type']} {event.get('name', event.get('source', ''))}")

    async def wait_for_agent_text(self, wait_seconds: float) -> str:
        self._new_text.clear()
        await asyncio.wait_for(self._new_text.wait(), wait_seconds)
        await asyncio.sleep(1.5)  # let the rest of the turn arrive
        return self.agent_text[-1]

    async def say(self, text: str) -> None:
        print(f"  user:  {text}")
        await self.room.local_participant.send_text(text, topic="lk.chat")


def check(condition: bool, message: str) -> None:
    print(("  ok    " if condition else "  FAIL  ") + message)
    if not condition:
        raise SystemExit(1)


async def poll(fn: Any, until: Any, wait_seconds: float, interval: float = 1.0) -> Any:
    deadline = time.monotonic() + wait_seconds
    while True:
        value = await fn()
        if until(value) or time.monotonic() > deadline:
            return value
        await asyncio.sleep(interval)


async def main(api: str, origin: str) -> None:
    email, password = os.environ["SMOKE_EMAIL"], os.environ["SMOKE_PASSWORD"]
    async with httpx.AsyncClient(base_url=api, headers={"origin": origin}, timeout=30) as client:
        print("1. Sign in and start a call")
        res = await client.post("/api/auth/login", json={"email": email, "password": password})
        check(res.status_code == 200, f"login ({res.status_code})")
        agents = (await client.get("/api/agents")).json()
        wanted = os.environ.get("SMOKE_AGENT")
        published = [
            a
            for a in agents
            if a["published_version_number"] is not None and wanted in (None, a["name"])
        ]
        check(bool(published), "a published agent (create one with `make seed-agent`)")
        res = await client.post("/api/calls", json={"agent_id": published[0]["id"]})
        check(res.status_code == 201, f"start call ({res.status_code})")
        call = res.json()
        call_id = call["call_id"]

        print("2. Join the room and talk to the agent")
        room = Room()
        await room.room.connect(call["livekit_url"], call["token"])
        greeting = await room.wait_for_agent_text(wait_seconds=30)
        check(bool(greeting), "agent greeted")
        await room.say("What time is it right now?")
        await room.wait_for_agent_text(wait_seconds=30)
        check(any(e.get("name") == "get_current_time" for e in room.events), "time tool called")
        await room.say("Great, that's all I needed. Goodbye!")
        await asyncio.wait_for(room.disconnected.wait(), timeout=40)
        check(True, "agent ended the call and the room closed")
        turns = [e for e in room.events if e["type"] == "turn"]
        check(
            len(turns) >= 4 and all(isinstance(t.get("committed_at_ms"), int) for t in turns),
            f"finished turns published live ({len(turns)})",
        )

        print("3. Check what was stored")

        async def detail() -> dict[str, Any]:
            return (await client.get(f"/api/calls/{call_id}")).json()

        data = await poll(detail, lambda d: d.get("status") not in ("pending", "in_progress"), 60)
        check(data["status"] == "completed", f"call completed ({data['status']})")
        check(data["end_reason"] == "agent_hangup", f"end reason ({data['end_reason']})")
        roles = [t["role"] for t in data["turns"]]
        check(roles.count("user") >= 2 and roles.count("assistant") >= 2, f"turns stored {roles}")
        assistant = [t for t in data["turns"] if t["role"] == "assistant"]
        check(any(t["tts_ttfb_ms"] for t in assistant), "TTS latency metrics stored")
        check(any(t["llm_ttft_ms"] for t in assistant), "LLM latency metrics stored")
        names = [t["name"] for t in data["tool_calls"]]
        check("get_current_time" in names and "end_call" in names, f"tool calls stored {names}")
        check(data["llm_input_tokens"] and data["tts_characters"], "usage stored")
        check(data["has_recording"], "recording stored")
        audio = await client.get(f"/api/calls/{call_id}/recording", headers={"range": "bytes=0-3"})
        check(audio.status_code == 206 and audio.content == b"OggS", "recording streams (Ogg)")

        print("4. Wait for post-call analysis")
        data = await poll(detail, lambda d: d["analysis_status"] in ("completed", "failed"), 120, 3)
        check(data["analysis_status"] == "completed", f"analysis {data['analysis_status']}")
        print(f"  summary: {data['summary']}")
        print(f"  sentiment={data['sentiment']} resolution={data['resolution']}")
    print(f"\nSmoke test passed. Call {call_id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}")
    parser.add_argument("--origin", default=ORIGIN_DEFAULT)
    args = parser.parse_args()
    try:
        asyncio.run(main(args.api, args.origin))
    except (TimeoutError, KeyError) as exc:
        sys.exit(f"Smoke test failed: {exc!r}")
