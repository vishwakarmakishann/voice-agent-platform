"""`voice-platform` command: one entry point for every process and admin task."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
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
    from voice_platform.db.models import User
    from voice_platform.enums import UserRole

    password_hash = hash_password(_read_new_password())

    async def _create() -> None:
        db = Database(get_common_settings())
        try:
            async with db.session() as session:
                email = args.email.lower()
                if await session.scalar(select(User).where(func.lower(User.email) == email)):
                    sys.exit(f"User {email} already exists")
                session.add(
                    User(
                        email=email,
                        display_name=args.name,
                        password_hash=password_hash,
                        role=UserRole(args.role),
                        is_active=True,
                    )
                )
        finally:
            await db.dispose()

    asyncio.run(_create())
    print(f"Created {args.role} user {args.email}")


def _cmd_openapi(args: argparse.Namespace) -> None:
    from voice_platform.api.app import create_app

    schema = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(schema, encoding="utf-8")
    else:
        sys.stdout.write(schema)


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

    p = sub.add_parser("create-user", help="Create a dashboard user")
    p.add_argument("--email", required=True)
    p.add_argument("--role", choices=["admin", "viewer"], default="viewer")
    p.add_argument("--name", default=None)
    p.set_defaults(func=_cmd_create_user)

    p = sub.add_parser("openapi", help="Print the OpenAPI schema (used to generate frontend types)")
    p.add_argument("--output", "-o")
    p.set_defaults(func=_cmd_openapi)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
