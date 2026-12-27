from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from livekit import api as lkapi
from sqlalchemy import select, text, update

from tests.conftest import ADMIN_PASSWORD, OTHER_PASSWORD, VIEWER_PASSWORD, AgentRef, login
from tests.factories import agent_settings, call_config
from voice_platform.agent.heartbeat import WorkerHeartbeat
from voice_platform.calls.repository import (
    CallOutcome,
    CallRepository,
    OrgCallRepository,
    TurnData,
)
from voice_platform.config import ApiSettings
from voice_platform.db.base import utcnow
from voice_platform.db.engine import Database
from voice_platform.db.models import AgentWorker, Organization, OrganizationMember, User
from voice_platform.enums import AnalysisStatus, CallStatus, EndReason, MemberRole, TurnRole
from voice_platform.storage import LocalStorage, recording_key
from voice_platform.workers import agent_available, forget_worker, record_heartbeat


def _jwt_claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


async def _switch_user(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    client.cookies.clear()
    res = await login(client, email, password)
    assert res.status_code == 200
    return res


# -- auth ---------------------------------------------------------------------


async def test_login_me_logout(
    app_client: httpx.AsyncClient, users: dict[str, User], orgs: dict[str, Organization]
) -> None:
    assert (await app_client.get("/api/auth/me")).status_code == 401
    res = await login(app_client, "ADMIN@example.com", ADMIN_PASSWORD)
    assert res.status_code == 200
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = (await app_client.get("/api/auth/me")).json()
    assert me["email"] == "admin@example.com" and me["is_platform_admin"] is False
    assert me["active_organization_id"] == str(orgs["acme"].id)
    assert [(m["organization"]["slug"], m["role"]) for m in me["organizations"]] == [
        ("acme", "owner")
    ]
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


async def test_change_own_password_signs_out_other_sessions(
    app_client: httpx.AsyncClient, settings: ApiSettings, users: dict[str, User]
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    other_session = app_client.cookies[settings.session_cookie_name]
    await _switch_user(app_client, "viewer@example.com", VIEWER_PASSWORD)
    wrong = {"current_password": "not-it", "new_password": "brand-new-password"}
    assert (await app_client.post("/api/auth/password", json=wrong)).status_code == 400
    body = {"current_password": VIEWER_PASSWORD, "new_password": "brand-new-password"}
    assert (await app_client.post("/api/auth/password", json=body)).status_code == 204
    assert (await app_client.get("/api/auth/me")).status_code == 200  # this session stays
    app_client.cookies.set(settings.session_cookie_name, other_session)
    assert (await app_client.get("/api/auth/me")).status_code == 401
    assert (await login(app_client, "viewer@example.com", "brand-new-password")).status_code == 200


# -- organizations: switching and isolation ---------------------------------------


async def _join(db: Database, organization: Organization, user: User, role: MemberRole) -> None:
    async with db.session() as session:
        session.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role=role))


async def test_switching_organization_changes_what_the_session_sees(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    acme_call = await _seed_finished_call(
        db, settings, orgs["acme"], agents["acme"], recording=False
    )
    globex_call = await _seed_finished_call(
        db, settings, orgs["globex"], agents["globex"], recording=False
    )
    await _join(db, orgs["globex"], users["viewer"], MemberRole.VIEWER)
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)

    async def listed() -> list[str]:
        return [c["id"] for c in (await app_client.get("/api/calls")).json()["items"]]

    assert await listed() == [str(acme_call)]
    switch = {"organization_id": str(orgs["globex"].id)}
    me = (await app_client.post("/api/auth/active-organization", json=switch)).json()
    assert me["active_organization_id"] == str(orgs["globex"].id)
    assert await listed() == [str(globex_call)]

    # The next login opens in the organization used last.
    res = await _switch_user(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert res.json()["active_organization_id"] == str(orgs["globex"].id)

    stranger = {"organization_id": str(uuid.uuid4())}
    res = await app_client.post("/api/auth/active-organization", json=stranger)
    assert res.status_code == 404


async def test_calls_of_another_organization_do_not_exist(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    call_id = await _seed_finished_call(db, settings, orgs["acme"], agents["acme"], recording=True)
    await login(app_client, "outsider@example.com", OTHER_PASSWORD)  # owner of globex
    assert (await app_client.get("/api/calls")).json()["items"] == []
    assert (await app_client.get(f"/api/calls/{call_id}")).status_code == 404
    assert (await app_client.get(f"/api/calls/{call_id}/recording")).status_code == 404
    assert (await app_client.delete(f"/api/calls/{call_id}")).status_code == 404
    assert (await app_client.post(f"/api/calls/{call_id}/restore")).status_code == 404
    assert (await app_client.post(f"/api/calls/{call_id}/reanalyze")).status_code == 409
    assert (await app_client.get("/api/stats")).json()["calls_by_status"] == {}
    assert (await app_client.get(f"/api/organizations/{orgs['acme'].id}")).status_code == 404
    members = await app_client.get(f"/api/organizations/{orgs['acme'].id}/members")
    assert members.status_code == 404


async def test_without_an_organization_nothing_is_visible(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    res = await login(app_client, "platform@example.com", OTHER_PASSWORD)
    assert res.json()["organizations"] == [] and res.json()["active_organization_id"] is None
    for path in ("/api/calls", "/api/stats"):
        res = await app_client.get(path)
        assert res.status_code == 403 and res.json()["detail"] == "No active organization"
    call = await app_client.post("/api/calls", json={"agent_id": str(uuid.uuid4())})
    assert call.status_code == 403


async def test_removed_member_loses_access_at_once(
    app_client: httpx.AsyncClient, users: dict[str, User], orgs: dict[str, Organization]
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    viewer_session = dict(app_client.cookies)
    await _switch_user(app_client, "admin@example.com", ADMIN_PASSWORD)
    acme = orgs["acme"].id
    res = await app_client.delete(f"/api/organizations/{acme}/members/{users['viewer'].id}")
    assert res.status_code == 204
    app_client.cookies.clear()
    app_client.cookies.update(viewer_session)
    assert (await app_client.get("/api/calls")).status_code == 403
    assert (await app_client.get("/api/auth/me")).json()["organizations"] == []


# -- organizations: platform admin and members ------------------------------------


async def test_platform_admin_creates_an_organization_and_its_owner(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)  # owner, not platform admin
    body = {"name": "Initech", "slug": "initech"}
    assert (await app_client.post("/api/organizations", json=body)).status_code == 403
    assert (await app_client.get("/api/organizations")).status_code == 403

    await _switch_user(app_client, "platform@example.com", OTHER_PASSWORD)
    created = await app_client.post("/api/organizations", json=body)
    assert created.status_code == 201
    org_id = created.json()["id"]
    assert (await app_client.post("/api/organizations", json=body)).status_code == 409
    bad_slug = {"name": "X", "slug": "Not A Slug"}
    assert (await app_client.post("/api/organizations", json=bad_slug)).status_code == 422

    members_url = f"/api/organizations/{org_id}/members"
    owner = {"email": "boss@initech.example", "role": "owner"}
    no_password = await app_client.post(members_url, json=owner)
    assert no_password.status_code == 422  # a new account needs a password
    owner["password"] = "boss-password-123"
    added = await app_client.post(members_url, json=owner)
    assert added.status_code == 201 and added.json()["role"] == "owner"
    organizations = (await app_client.get("/api/organizations")).json()
    assert {o["slug"]: o["member_count"] for o in organizations} == {
        "acme": 2,
        "globex": 1,
        "initech": 1,
    }

    res = await _switch_user(app_client, "boss@initech.example", "boss-password-123")
    assert res.json()["active_organization_id"] == org_id


async def test_member_rules(
    app_client: httpx.AsyncClient, users: dict[str, User], orgs: dict[str, Organization]
) -> None:
    acme = orgs["acme"].id
    members_url = f"/api/organizations/{acme}/members"
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.get(members_url)).status_code == 403

    await _switch_user(app_client, "admin@example.com", ADMIN_PASSWORD)  # the only owner
    me = users["admin"].id
    last_owner = await app_client.patch(f"{members_url}/{me}", json={"role": "admin"})
    assert last_owner.status_code == 400
    assert (await app_client.delete(f"{members_url}/{me}")).status_code == 400

    # An existing account joins without a password; adding it twice conflicts.
    outsider = {"email": "outsider@example.com", "role": "admin"}
    assert (await app_client.post(members_url, json=outsider)).status_code == 201
    assert (await app_client.post(members_url, json=outsider)).status_code == 409
    listed = {m["email"]: m["role"] for m in (await app_client.get(members_url)).json()}
    assert listed == {
        "admin@example.com": "owner",
        "viewer@example.com": "viewer",
        "outsider@example.com": "admin",
    }

    # An admin manages viewers and admins, but not owners.
    await _switch_user(app_client, "outsider@example.com", OTHER_PASSWORD)
    viewer_url = f"{members_url}/{users['viewer'].id}"
    assert (await app_client.patch(viewer_url, json={"role": "owner"})).status_code == 403
    assert (
        await app_client.patch(f"{members_url}/{me}", json={"role": "viewer"})
    ).status_code == 403
    assert (await app_client.patch(viewer_url, json={"role": "admin"})).status_code == 200
    new_owner = {"email": "second@example.com", "role": "owner", "password": "second-pass-123"}
    assert (await app_client.post(members_url, json=new_owner)).status_code == 403

    # With a second owner, the first one can step down.
    await _switch_user(app_client, "admin@example.com", ADMIN_PASSWORD)
    assert (await app_client.post(members_url, json=new_owner)).status_code == 201
    step_down = await app_client.patch(f"{members_url}/{me}", json={"role": "admin"})
    assert step_down.status_code == 200
    rename = await app_client.patch(f"/api/organizations/{acme}", json={"name": "Acme Corp"})
    assert rename.status_code == 403  # no longer an owner


async def test_platform_admin_manages_accounts(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    assert (await app_client.get("/api/users")).status_code == 403

    await _switch_user(app_client, "platform@example.com", OTHER_PASSWORD)
    emails = {u["email"] for u in (await app_client.get("/api/users")).json()}
    assert emails == {
        "admin@example.com",
        "viewer@example.com",
        "outsider@example.com",
        "platform@example.com",
    }
    me = users["platform"].id
    revoke_self = await app_client.patch(f"/api/users/{me}", json={"is_platform_admin": False})
    assert revoke_self.status_code == 400
    viewer = users["viewer"].id
    deactivated = await app_client.patch(f"/api/users/{viewer}", json={"is_active": False})
    assert deactivated.status_code == 200 and deactivated.json()["is_active"] is False
    app_client.cookies.clear()
    assert (await login(app_client, "viewer@example.com", VIEWER_PASSWORD)).status_code == 401


# -- calls --------------------------------------------------------------------


@pytest.mark.usefixtures("agent_online")
async def test_start_call_mints_token_with_explicit_dispatch(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    res = await app_client.post("/api/calls", json={"agent_id": str(agents["acme"].id)})
    assert res.status_code == 201
    data = res.json()
    claims = _jwt_claims(data["token"])
    assert claims["video"]["room"] == data["room_name"]
    assert claims["sub"].startswith(f"web-{users['viewer'].id}")
    dispatch = claims["roomConfig"]["agents"][0]
    assert dispatch["agentName"] == settings.agent_name
    metadata = json.loads(dispatch["metadata"])
    assert metadata["call_id"] == data["call_id"]
    assert metadata["organization_id"] == str(orgs["acme"].id)
    assert metadata["agent_version_id"] == str(agents["acme"].version_id)
    # The token verifies with the server secret.
    verifier = lkapi.TokenVerifier(
        settings.livekit_api_key, settings.livekit_api_secret.get_secret_value()
    )
    assert verifier.verify(data["token"]).identity == claims["sub"]

    async with db.session() as session:
        call = await CallRepository(session).get(uuid.UUID(data["call_id"]))
    assert call is not None and call.status is CallStatus.PENDING
    assert call.organization_id == orgs["acme"].id


async def _seed_finished_call(
    db: Database, settings: ApiSettings, org: Organization, agent: AgentRef, *, recording: bool
) -> uuid.UUID:
    async with db.session() as session:
        call = await OrgCallRepository(session, org.id).create_web_call(
            f"room-{uuid.uuid4()}", None, agent_id=agent.id, agent_version_id=agent.version_id
        )
        call_id = call.id
        await CallRepository(session).start_call(
            call_id,
            room_name=call.room_name,
            channel=call.channel,
            organization_id=org.id,
            started_at=datetime.now(UTC),
            agent_id=agent.id,
            agent_version_id=agent.version_id,
            participant_identity="web-x",
            models={"llm_provider": "groq", "llm_model": "m"},
            config=call_config(),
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
        key = recording_key(org.id, call_id)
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
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    call_id = await _seed_finished_call(db, settings, orgs["acme"], agents["acme"], recording=True)
    other = await _seed_finished_call(db, settings, orgs["acme"], agents["acme"], recording=False)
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
    assert page["items"][0]["agent_name"] == "Support"
    by_agent = await app_client.get("/api/calls", params={"agent_id": str(uuid.uuid4())})
    assert by_agent.json()["items"] == []

    detail = (await app_client.get(f"/api/calls/{call_id}")).json()
    assert detail["status"] == "completed" and detail["end_reason"] == "caller_hangup"
    assert [t["role"] for t in detail["turns"]] == ["user", "assistant"]
    assert detail["turn_count"] == 2 and detail["error_count"] == 1
    assert detail["avg_e2e_latency_ms"] == 700
    assert detail["tool_calls"][0]["arguments"] == {"a": 1}
    assert detail["has_recording"] is True
    assert (detail["agent_name"], detail["agent_version_number"]) == ("Support", 1)
    assert detail["agent_version_status"] == "published"
    config = detail["config"]
    assert config["prompt"] == "You are a test agent." and len(config["prompt_sha256"]) == 64
    assert [m["model"] for m in config["llm"]] == ["test-model"]

    full = await app_client.get(f"/api/calls/{call_id}/recording")
    assert full.status_code == 200 and full.headers["content-type"] == "audio/ogg"
    part = await app_client.get(f"/api/calls/{call_id}/recording", headers={"range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"OggS"
    assert (await app_client.get(f"/api/calls/{other}/recording")).status_code == 404
    assert (await app_client.get(f"/api/calls/{uuid.uuid4()}")).status_code == 404

    # A call the agent never started (or recorded before configurations were) has none.
    async with db.session() as session:
        unstarted = await OrgCallRepository(session, orgs["acme"].id).create_web_call(
            "room-x", None, agent_id=agents["acme"].id, agent_version_id=agents["acme"].version_id
        )
    assert (await app_client.get(f"/api/calls/{unstarted.id}")).json()["config"] is None


async def test_delete_restore_and_reanalyze_need_an_organization_admin(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    call_id = await _seed_finished_call(db, settings, orgs["acme"], agents["acme"], recording=False)
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.delete(f"/api/calls/{call_id}")).status_code == 403
    await _switch_user(app_client, "admin@example.com", ADMIN_PASSWORD)
    assert (await app_client.delete(f"/api/calls/{call_id}")).status_code == 204
    listed = (await app_client.get("/api/calls")).json()["items"]
    assert all(c["id"] != str(call_id) for c in listed)
    deleted = (await app_client.get("/api/calls", params={"deleted": "only"})).json()["items"]
    assert [c["id"] for c in deleted] == [str(call_id)]
    assert (await app_client.post(f"/api/calls/{call_id}/restore")).status_code == 204
    assert (await app_client.post(f"/api/calls/{call_id}/reanalyze")).status_code == 202


async def test_stats(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    await _seed_finished_call(db, settings, orgs["acme"], agents["acme"], recording=False)
    await _seed_finished_call(
        db, settings, orgs["globex"], agents["globex"], recording=False
    )  # not counted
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


async def test_calls_per_day_are_utc_days_whatever_the_database_time_zone(
    users: dict[str, User], orgs: dict[str, Organization], agents: dict[str, AgentRef], db: Database
) -> None:
    late = datetime(2026, 12, 26, 20, 0, tzinfo=UTC)  # already Dec 27 in India
    async with db.session() as session:
        call = await OrgCallRepository(session, orgs["acme"].id).create_web_call(
            "room-late",
            users["admin"].id,
            agent_id=agents["acme"].id,
            agent_version_id=agents["acme"].version_id,
        )
        call.created_at = late
    async with db.session() as session:
        await session.execute(text("SET LOCAL timezone = 'Asia/Kolkata'"))
        stats = await OrgCallRepository(session, orgs["acme"].id).stats(
            late - timedelta(days=1), late + timedelta(days=1)
        )
    assert stats["calls_per_day"] == [{"day": date(2026, 12, 26), "count": 1}]


# -- webhooks & health --------------------------------------------------------


async def test_livekit_webhook_records_room_finished(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    async with db.session() as session:
        call = await OrgCallRepository(session, orgs["acme"].id).create_web_call(
            "room-crashed",
            users["admin"].id,
            agent_id=agents["acme"].id,
            agent_version_id=agents["acme"].version_id,
        )
        call_id = call.id
    body = json.dumps({"event": "room_finished", "room": {"name": "room-crashed"}})
    assert (
        await app_client.post(
            "/api/webhooks/livekit", content=body, headers={"authorization": "bad"}
        )
    ).status_code == 401

    joined = {
        "event": "participant_joined",
        "room": {"name": "room-crashed"},
        "participant": {"identity": "agent-AJ_1", "kind": "AGENT"},
    }
    assert (await _send_webhook(app_client, settings, joined)).status_code == 204
    res = await _send_webhook(app_client, settings, json.loads(body))
    assert res.status_code == 204
    async with db.session() as session:
        stored = await CallRepository(session).get(call_id)
    # The agent joined and finalizes after the room closes; the webhook must not decide.
    assert stored is not None
    assert stored.status is CallStatus.PENDING
    assert stored.agent_joined_at is not None and stored.room_finished_at is not None


async def test_a_call_no_agent_joined_fails_when_its_room_closes(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    async with db.session() as session:
        call = await OrgCallRepository(session, orgs["acme"].id).create_web_call(
            "room-empty",
            users["admin"].id,
            agent_id=agents["acme"].id,
            agent_version_id=agents["acme"].version_id,
        )
    caller = {
        "event": "participant_joined",
        "room": {"name": "room-empty"},
        "participant": {"identity": "web-caller", "kind": "STANDARD"},
    }
    await _send_webhook(app_client, settings, caller)
    finished = {"event": "room_finished", "room": {"name": "room-empty"}}
    assert (await _send_webhook(app_client, settings, finished)).status_code == 204
    async with db.session() as session:
        stored = await CallRepository(session).get(call.id)
    assert stored is not None and stored.agent_joined_at is None
    assert stored.status is CallStatus.FAILED and stored.end_reason is EndReason.NO_AGENT
    assert stored.ended_at is not None


async def test_calls_start_only_while_an_agent_is_running(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    agents: dict[str, AgentRef],
    settings: ApiSettings,
    db: Database,
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    call = {"agent_id": str(agents["acme"].id)}
    refused = await app_client.post("/api/calls", json=call)
    assert refused.status_code == 503 and "not running" in refused.json()["detail"]
    async with db.session() as session:
        await record_heartbeat(
            session, "AW_old", agent_name=settings.agent_name, host="h", started_at=utcnow()
        )
        await session.execute(
            update(AgentWorker).values(last_seen_at=utcnow() - timedelta(minutes=5))
        )
    stale = await app_client.post("/api/calls", json=call)
    assert stale.status_code == 503  # a worker that stopped reporting does not count
    async with db.session() as session:
        await record_heartbeat(
            session, "AW_old", agent_name=settings.agent_name, host="h", started_at=utcnow()
        )
    assert (await app_client.post("/api/calls", json=call)).status_code == 201
    async with db.session() as session:
        await forget_worker(session, "AW_old")
    assert (await app_client.post("/api/calls", json=call)).status_code == 503


async def _send_webhook(
    client: httpx.AsyncClient, settings: ApiSettings, event: Mapping[str, object]
) -> httpx.Response:
    body = json.dumps(event)
    sha = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    token = (
        lkapi.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
        .with_sha256(sha)
        .to_jwt()
    )
    return await client.post(
        "/api/webhooks/livekit",
        content=body,
        headers={"authorization": token, "content-type": "application/webhook+json"},
    )


async def test_health(app_client: httpx.AsyncClient) -> None:
    assert (await app_client.get("/healthz")).json() == {"status": "ok"}
    assert (await app_client.get("/readyz")).status_code == 200


async def test_the_worker_heartbeat_reports_in_until_it_is_forgotten(
    settings: ApiSettings, db: Database, clean_db: Database
) -> None:
    worker_settings = agent_settings(
        database_url=settings.database_url.get_secret_value(),
        agent_name=settings.agent_name,
        agent_heartbeat_seconds=0.05,
        agent_stale_after_seconds=1,
    )
    heartbeat = WorkerHeartbeat(worker_settings)
    heartbeat.on_registered("AW_live", None)
    await asyncio.sleep(0.3)
    async with db.session() as session:
        assert await agent_available(session, settings.agent_name, 1)
    heartbeat.on_registered("AW_reconnected", None)  # LiveKit re-registered the worker
    await asyncio.sleep(0.3)
    await heartbeat.forget()
    async with db.session() as session:
        ids = set((await session.scalars(select(AgentWorker.id))).all())
    assert ids == {"AW_live"}  # the current id is removed; the old one goes stale on its own
