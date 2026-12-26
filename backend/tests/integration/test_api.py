from __future__ import annotations

import base64
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from livekit import api as lkapi

from tests.conftest import ADMIN_PASSWORD, VIEWER_PASSWORD, login
from voice_platform.calls.repository import CallOutcome, CallRepository, TurnData
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import User
from voice_platform.enums import AnalysisStatus, CallStatus, EndReason, TurnRole
from voice_platform.storage import LocalStorage, recording_key


def _jwt_claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


# -- auth ---------------------------------------------------------------------


async def test_login_me_logout(app_client: httpx.AsyncClient, users: dict[str, User]) -> None:
    assert (await app_client.get("/api/auth/me")).status_code == 401
    res = await login(app_client, "ADMIN@example.com", ADMIN_PASSWORD)
    assert res.status_code == 200
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = await app_client.get("/api/auth/me")
    assert me.json()["email"] == "admin@example.com" and me.json()["role"] == "admin"
    assert (await app_client.post("/api/auth/logout")).status_code == 204
    app_client.cookies.clear()
    assert (await app_client.get("/api/auth/me")).status_code == 401


async def test_login_failures_are_uniform(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    wrong = await login(app_client, "admin@example.com", "nope")
    unknown = await login(app_client, "ghost@example.com", "nope")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_login_is_rate_limited(app_client: httpx.AsyncClient, users: dict[str, User]) -> None:
    codes = [(await login(app_client, "admin@example.com", "bad")).status_code for _ in range(11)]
    assert codes[-1] == 429


async def test_cross_origin_writes_are_rejected(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    res = await app_client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": ADMIN_PASSWORD},
        headers={"origin": "https://evil.example"},
    )
    assert res.status_code == 403
    del app_client.headers["origin"]
    res = await app_client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"})
    assert res.status_code == 403


# -- users --------------------------------------------------------------------


async def test_user_management_requires_admin(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.get("/api/users")).status_code == 403
    app_client.cookies.clear()

    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    body = {"email": "new@example.com", "password": "new-password-123", "role": "viewer"}
    created = await app_client.post("/api/users", json=body)
    assert created.status_code == 201
    assert (await app_client.post("/api/users", json=body)).status_code == 409
    short = {**body, "email": "x@example.com", "password": "short"}
    assert (await app_client.post("/api/users", json=short)).status_code == 422
    admin_id = users["admin"].id
    res = await app_client.patch(f"/api/users/{admin_id}", json={"is_active": False})
    assert res.status_code == 400  # cannot deactivate yourself / last admin


# -- calls --------------------------------------------------------------------


async def test_start_call_mints_token_with_explicit_dispatch(
    app_client: httpx.AsyncClient, users: dict[str, User], settings: ApiSettings, db: Database
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    res = await app_client.post("/api/calls")
    assert res.status_code == 201
    data = res.json()
    claims = _jwt_claims(data["token"])
    assert claims["video"]["room"] == data["room_name"]
    assert claims["sub"].startswith(f"web-{users['viewer'].id}")
    dispatch = claims["roomConfig"]["agents"][0]
    assert dispatch["agentName"] == settings.agent_name
    assert json.loads(dispatch["metadata"])["call_id"] == data["call_id"]
    # The token verifies with the server secret.
    verifier = lkapi.TokenVerifier(
        settings.livekit_api_key, settings.livekit_api_secret.get_secret_value()
    )
    assert verifier.verify(data["token"]).identity == claims["sub"]

    async with db.session() as session:
        call = await CallRepository(session).get(uuid.UUID(data["call_id"]))
    assert call is not None and call.status is CallStatus.PENDING


async def _seed_finished_call(db: Database, settings: ApiSettings, *, recording: bool) -> uuid.UUID:
    async with db.session() as session:
        repo = CallRepository(session)
        call = await repo.create_web_call(f"room-{uuid.uuid4()}", None)
        call_id = call.id
        await repo.start_call(
            call_id,
            room_name=call.room_name,
            channel=call.channel,
            participant_identity="web-x",
            models={"llm_provider": "groq", "llm_model": "m"},
        )
    async with db.session() as session:
        repo = CallRepository(session)
        await repo.add_turn(call_id, TurnData(1, TurnRole.USER, "hello", transcription_delay_ms=80))
        await repo.add_turn(call_id, TurnData(2, TurnRole.ASSISTANT, "hi", e2e_latency_ms=700))
        await repo.add_tool_call(
            call_id, after_position=1, name="t", arguments={"a": 1}, output="ok", is_error=False
        )
        await repo.add_error(call_id, source="tts", message="boom", recoverable=True)
    key = None
    if recording:
        key = recording_key(str(call_id))
        src = settings.storage_local_dir / "src.ogg"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(b"OggS" + bytes(996))
        await LocalStorage(settings.storage_local_dir).put_file(key, src)
    async with db.session() as session:
        await CallRepository(session).finalize(
            call_id,
            CallOutcome(
                status=CallStatus.COMPLETED,
                end_reason=EndReason.CALLER_HANGUP,
                ended_at=datetime.now(UTC),
                duration_ms=5000,
                analysis_status=AnalysisStatus.PENDING,
                recording_key=key,
                recording_content_type="audio/ogg" if key else None,
            ),
        )
    return call_id


async def test_call_list_detail_and_recording(
    app_client: httpx.AsyncClient, users: dict[str, User], settings: ApiSettings, db: Database
) -> None:
    call_id = await _seed_finished_call(db, settings, recording=True)
    other = await _seed_finished_call(db, settings, recording=False)
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)

    page = (await app_client.get("/api/calls", params={"limit": 1})).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    assert page["items"][0]["id"] == str(other)  # newest first
    page2 = (
        await app_client.get("/api/calls", params={"limit": 1, "cursor": page["next_cursor"]})
    ).json()
    assert page2["items"][0]["id"] == str(call_id) and page2["next_cursor"] is None
    assert (await app_client.get("/api/calls", params={"cursor": "garbage"})).status_code == 400
    with_errors = (await app_client.get("/api/calls", params={"has_errors": "true"})).json()[
        "items"
    ]
    # both seeded calls have one error
    assert {c["id"] for c in with_errors} == {str(call_id), str(other)}
    assert page["items"][0]["llm_provider"] == "groq"

    detail = (await app_client.get(f"/api/calls/{call_id}")).json()
    assert detail["status"] == "completed" and detail["end_reason"] == "caller_hangup"
    assert [t["role"] for t in detail["turns"]] == ["user", "assistant"]
    assert detail["turn_count"] == 2 and detail["error_count"] == 1
    assert detail["avg_e2e_latency_ms"] == 700
    assert detail["tool_calls"][0]["arguments"] == {"a": 1}
    assert detail["has_recording"] is True

    full = await app_client.get(f"/api/calls/{call_id}/recording")
    assert full.status_code == 200 and full.headers["content-type"] == "audio/ogg"
    part = await app_client.get(f"/api/calls/{call_id}/recording", headers={"range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"OggS"
    assert (await app_client.get(f"/api/calls/{other}/recording")).status_code == 404
    assert (await app_client.get(f"/api/calls/{uuid.uuid4()}")).status_code == 404


async def test_delete_restore_and_reanalyze_are_admin_only(
    app_client: httpx.AsyncClient, users: dict[str, User], settings: ApiSettings, db: Database
) -> None:
    call_id = await _seed_finished_call(db, settings, recording=False)
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.delete(f"/api/calls/{call_id}")).status_code == 403
    app_client.cookies.clear()
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    assert (await app_client.delete(f"/api/calls/{call_id}")).status_code == 204
    listed = (await app_client.get("/api/calls")).json()["items"]
    assert all(c["id"] != str(call_id) for c in listed)
    deleted = (await app_client.get("/api/calls", params={"deleted": "only"})).json()["items"]
    assert [c["id"] for c in deleted] == [str(call_id)]
    assert (await app_client.post(f"/api/calls/{call_id}/restore")).status_code == 204
    assert (await app_client.post(f"/api/calls/{call_id}/reanalyze")).status_code == 202


async def test_stats(
    app_client: httpx.AsyncClient, users: dict[str, User], settings: ApiSettings, db: Database
) -> None:
    await _seed_finished_call(db, settings, recording=False)
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    stats = (await app_client.get("/api/stats")).json()
    assert stats["calls_by_status"] == {"completed": 1}
    assert stats["latency"]["e2e_latency_ms"]["p50"] == 700
    assert stats["latency"]["transcription_delay_ms"]["samples"] == 1
    bad = await app_client.get(
        "/api/stats",
        params={
            "created_from": datetime.now(UTC).isoformat(),
            "created_to": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        },
    )
    assert bad.status_code == 400


# -- webhooks & health --------------------------------------------------------


async def test_livekit_webhook_records_room_finished(
    app_client: httpx.AsyncClient, users: dict[str, User], settings: ApiSettings, db: Database
) -> None:
    async with db.session() as session:
        call = await CallRepository(session).create_web_call("room-crashed", users["admin"].id)
        call_id = call.id
    body = json.dumps({"event": "room_finished", "room": {"name": "room-crashed"}})
    assert (
        await app_client.post(
            "/api/webhooks/livekit", content=body, headers={"authorization": "bad"}
        )
    ).status_code == 401

    sha = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    token = (
        lkapi.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
        .with_sha256(sha)
        .to_jwt()
    )
    res = await app_client.post(
        "/api/webhooks/livekit",
        content=body,
        headers={"authorization": token, "content-type": "application/webhook+json"},
    )
    assert res.status_code == 204
    async with db.session() as session:
        stored = await CallRepository(session).get(call_id)
    # The agent finalizes after the room closes; the webhook must not decide the status.
    assert stored is not None
    assert stored.status is CallStatus.PENDING
    assert stored.room_finished_at is not None


async def test_health(app_client: httpx.AsyncClient) -> None:
    assert (await app_client.get("/healthz")).json() == {"status": "ok"}
    assert (await app_client.get("/readyz")).status_code == 200
