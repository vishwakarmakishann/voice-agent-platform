"""`voice-platform` command: one entry point for every process and admin task."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import re
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[2]


def _cmd_api(args: argparse.Namespace) -> None:
    import uvicorn

    from voice_platform.config import get_api_settings

    settings = get_api_settings()
    uvicorn.run(
        "voice_platform.api.app:create_app",
        factory=True,
        host=args.host or settings.api_host,
        port=args.port or settings.api_port,
        reload=args.reload,
        log_config=None,  # our logging config is installed by the app
        proxy_headers=False,
    )


def _cmd_agent(args: argparse.Namespace) -> None:
    from voice_platform.agent.worker import run

    run(args.livekit_args)


def _cmd_analytics(_: argparse.Namespace) -> None:
    from voice_platform.analytics.worker import run

    run()


def _cmd_migrate(args: argparse.Namespace) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(_BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND_DIR / "migrations"))
    command.upgrade(config, args.revision)


def _read_new_password() -> str:
    """VP_NEW_USER_PASSWORD for scripts; otherwise prompt (twice) until the password is valid."""
    from voice_platform.auth.passwords import MIN_PASSWORD_LENGTH

    from_env = os.environ.get("VP_NEW_USER_PASSWORD")
    if from_env is not None:
        if len(from_env) < MIN_PASSWORD_LENGTH:
            sys.exit(f"VP_NEW_USER_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters")
        return from_env
    while True:
        password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters): ")
        if len(password) < MIN_PASSWORD_LENGTH:
            print(f"Too short ({len(password)} characters). Try again.")
            continue
        if getpass.getpass("Repeat password: ") != password:
            print("Passwords do not match. Try again.")
            continue
        return password


def _cmd_create_user(args: argparse.Namespace) -> None:
    from sqlalchemy import func, select

    from voice_platform.auth.passwords import hash_password
    from voice_platform.config import get_common_settings
    from voice_platform.db.engine import Database
    from voice_platform.db.models import Organization, OrganizationMember, User
    from voice_platform.enums import MemberRole

    if args.role and not args.org:
        sys.exit("--role needs --org")
    password_hash = hash_password(_read_new_password())

    async def _create() -> None:
        db = Database(get_common_settings())
        try:
            async with db.session() as session:
                email = args.email.lower()
                if await session.scalar(select(User).where(func.lower(User.email) == email)):
                    sys.exit(f"User {email} already exists")
                organization = None
                if args.org:
                    organization = await session.scalar(
                        select(Organization).where(Organization.slug == args.org)
                    )
                    if organization is None:
                        sys.exit(f"No organization with the short name {args.org!r}")
                user = User(
                    email=email,
                    display_name=args.name,
                    password_hash=password_hash,
                    is_platform_admin=args.platform_admin,
                    is_active=True,
                )
                session.add(user)
                await session.flush()
                if organization is not None:
                    session.add(
                        OrganizationMember(
                            organization_id=organization.id,
                            user_id=user.id,
                            role=MemberRole(args.role or MemberRole.VIEWER),
                        )
                    )
                    user.last_organization_id = organization.id
        finally:
            await db.dispose()

    asyncio.run(_create())
    kind = "platform admin" if args.platform_admin else "user"
    joined = f" ({args.role or MemberRole.VIEWER} of {args.org})" if args.org else ""
    print(f"Created {kind} {args.email}{joined}")


def _cmd_create_org(args: argparse.Namespace) -> None:
    from sqlalchemy import func, select

    from voice_platform.config import get_common_settings
    from voice_platform.db.engine import Database
    from voice_platform.db.models import SLUG_PATTERN, Organization, OrganizationMember, User
    from voice_platform.enums import MemberRole

    if not re.fullmatch(SLUG_PATTERN, args.slug):
        sys.exit("--slug: lowercase letters, digits and inner hyphens, at most 63 characters")

    async def _create() -> None:
        db = Database(get_common_settings())
        try:
            async with db.session() as session:
                owner = None
                if args.owner:
                    owner_email = args.owner.lower()
                    owner = await session.scalar(
                        select(User).where(func.lower(User.email) == owner_email)
                    )
                    if owner is None:
                        sys.exit(f"No user {owner_email}; create it first with create-user")
                if await session.scalar(select(Organization).where(Organization.slug == args.slug)):
                    sys.exit(f"The short name {args.slug!r} is already taken")
                organization = Organization(
                    name=args.name, slug=args.slug, created_by_user_id=owner.id if owner else None
                )
                session.add(organization)
                await session.flush()
                if owner is not None:
                    session.add(
                        OrganizationMember(
                            organization_id=organization.id,
                            user_id=owner.id,
                            role=MemberRole.OWNER,
                        )
                    )
                    owner.last_organization_id = organization.id
        finally:
            await db.dispose()

    asyncio.run(_create())
    print(
        f"Created organization {args.name} ({args.slug})"
        + (f", owner {args.owner}" if args.owner else "")
    )


def _cmd_create_agent(args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from voice_platform.agent_definitions.definition import AgentDefinition
    from voice_platform.agent_definitions.repository import AgentRepository, Conflict
    from voice_platform.config import AgentSeedSettings, get_common_settings
    from voice_platform.db.engine import Database
    from voice_platform.db.models import Organization, OrganizationMember
    from voice_platform.enums import MemberRole
    from voice_platform.tools.repository import current_tools

    definition = AgentDefinition.from_seed(AgentSeedSettings())

    async def _create() -> None:
        db = Database(get_common_settings())
        try:
            async with db.session() as session:
                organization = await session.scalar(
                    select(Organization).where(Organization.slug == args.org)
                )
                if organization is None:
                    sys.exit(f"No organization with the short name {args.org!r}")
                # Attributed to the organization's first owner, who will manage the agent.
                owner = await session.scalar(
                    select(OrganizationMember.user_id)
                    .where(
                        OrganizationMember.organization_id == organization.id,
                        OrganizationMember.role == MemberRole.OWNER,
                    )
                    .order_by(OrganizationMember.created_at)
                    .limit(1)
                )
                if owner is None:
                    sys.exit(f"Organization {args.org!r} has no owner yet; add one first")
                repo = AgentRepository(session, organization.id)
                try:
                    agent = await repo.create(args.name, definition, owner)
                except Conflict as exc:
                    sys.exit(str(exc))
                draft = await repo.draft(agent)
                if draft is None:
                    raise RuntimeError("A new agent always has a draft")
                tools = await current_tools(session, organization.id, definition)
                await repo.publish(
                    agent,
                    expected_revision=draft.revision,
                    notes="Created from the environment (create-agent)",
                    user_id=owner,
                    tool_snapshots=tools.custom_json(),
                    builtin_tool_settings=tools.builtins_json(),
                )
        finally:
            await db.dispose()

    asyncio.run(_create())
    print(f"Created and published agent {args.name!r} in {args.org} from the environment")


def _cmd_openapi(args: argparse.Namespace) -> None:
    from voice_platform.api.app import create_app

    schema = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(schema, encoding="utf-8")
    else:
        sys.stdout.write(schema)


def _cmd_demo_inventory(args: argparse.Namespace) -> None:
    from voice_platform.config import get_common_settings
    from voice_platform.demo.inventory import AGENT_NAME, DATABASE, DemoError, set_up

    settings = get_common_settings()
    try:
        result = asyncio.run(set_up(settings, args.org, args.models_from))
    except DemoError as exc:
        sys.exit(str(exc))
    print(f"Database {DATABASE!r} rebuilt: {result.products} random products,")
    print(f"  {len(result.samples)} past orders; the agent's database password was rotated.")
    print(f"Tools: {result.tools_created} created, {result.tools_updated} updated.")
    if result.agent_created:
        print(f"Agent {AGENT_NAME!r} created and published (models from {result.models_from!r}).")
    else:
        print(f"Agent {AGENT_NAME!r}: prompt and tools reset and published; models kept.")
    print("Some customers to try (phone, order, status):")
    for sample in result.samples:  # at most a few dozen
        print(
            f"  {sample.customer_name}: {sample.customer_phone}, order {sample.order_number},"
            f" {sample.status}"
        )
    if not settings.tools_allow_private_networks:
        print("Note: the database is on a private address; set TOOLS_ALLOW_PRIVATE_NETWORKS=true")


def _cmd_secret_key(_: argparse.Namespace) -> None:
    from voice_platform.tools.secrets import generate_key

    print(generate_key())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="voice-platform")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("api", help="Run the HTTP API")
    p.add_argument("--host", help="Overrides API_HOST")
    p.add_argument("--port", type=int, help="Overrides API_PORT")
    p.add_argument("--reload", action="store_true", help="Reload on code changes (development)")
    p.set_defaults(func=_cmd_api)

    p = sub.add_parser("agent", help="Run the LiveKit agent worker (args go to LiveKit: dev|start)")
    p.add_argument("livekit_args", nargs=argparse.REMAINDER)
    p.set_defaults(func=_cmd_agent)

    p = sub.add_parser("analytics", help="Run the post-call analytics worker")
    p.set_defaults(func=_cmd_analytics)

    p = sub.add_parser("migrate", help="Apply database migrations")
    p.add_argument("revision", nargs="?", default="head")
    p.set_defaults(func=_cmd_migrate)

    p = sub.add_parser("create-user", help="Create a user account")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default=None)
    p.add_argument(
        "--platform-admin", action="store_true", help="Can create organizations and manage accounts"
    )
    p.add_argument("--org", help="Short name of an organization to join")
    p.add_argument("--role", choices=["owner", "admin", "viewer"], help="Role in --org (viewer)")
    p.set_defaults(func=_cmd_create_user)

    p = sub.add_parser("create-org", help="Create an organization")
    p.add_argument("--name", required=True)
    p.add_argument("--slug", required=True, help="Short name: lowercase letters, digits, hyphens")
    p.add_argument("--owner", help="Email of an existing user to make the owner")
    p.set_defaults(func=_cmd_create_org)

    p = sub.add_parser(
        "create-agent",
        help="Create and publish an organization's agent from the agent variables in .env",
    )
    p.add_argument("--org", required=True, help="Short name of the organization")
    p.add_argument("--name", required=True, help="Agent name, e.g. 'Support agent'")
    p.set_defaults(func=_cmd_create_agent)

    p = sub.add_parser(
        "demo-inventory",
        help="Create a demo store database, its tools and an inventory agent in an organization",
    )
    p.add_argument("--org", required=True, help="Short name of the organization")
    p.add_argument(
        "--models-from",
        help="Agent to copy models and voice from (default: the newest published agent)",
    )
    p.set_defaults(func=_cmd_demo_inventory)

    p = sub.add_parser("secret-key", help="Print a new key for SECRET_ENCRYPTION_KEY")
    p.set_defaults(func=_cmd_secret_key)

    p = sub.add_parser("openapi", help="Print the OpenAPI schema (used to generate frontend types)")
    p.add_argument("--output", "-o")
    p.set_defaults(func=_cmd_openapi)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
