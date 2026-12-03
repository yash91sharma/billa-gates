"""Admin recovery and operational CLI (`python -m app.cli ...`)."""

import argparse
import asyncio
import json
from collections.abc import Callable, Sequence

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth import admin, sessions
from app.db.database import async_session_maker, engine

_RESET_NEXT_STEP = (
    "Restart Billa-Gates (docker restart billa-gates). "
    "Then get the setup token from the container log."
)


def _make_session_factory() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    return engine, async_session_maker


async def _run_reset_admin() -> None:
    eng, factory = _make_session_factory()
    try:
        await admin.reset_admin(factory)
    finally:
        await eng.dispose()


async def _run_revoke_sessions() -> None:
    eng, factory = _make_session_factory()
    try:
        await sessions.delete_all_sessions(factory)
    finally:
        await eng.dispose()


def reset_admin(_args: argparse.Namespace) -> None:
    """Delete admin credentials, passkeys, sessions, and push subscriptions."""
    asyncio.run(_run_reset_admin())
    print(f"The admin is reset. {_RESET_NEXT_STEP}")


def revoke_sessions(_args: argparse.Namespace) -> None:
    """Delete all active login sessions while keeping admin and passkeys intact."""
    asyncio.run(_run_revoke_sessions())
    print("All sessions are revoked.")


def openapi(_args: argparse.Namespace) -> None:
    """Print the OpenAPI schema as JSON to stdout."""
    from app.main import app

    print(json.dumps(app.openapi(), indent=2))


_COMMANDS: dict[str, tuple[str, Callable[[argparse.Namespace], None]]] = {
    "reset-admin": (
        "Delete admin password, TOTP, passkeys, sessions, and push subscriptions.",
        reset_admin,
    ),
    "revoke-sessions": ("Delete all active login sessions.", revoke_sessions),
    "openapi": ("Write the OpenAPI schema as JSON to stdout.", openapi),
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billa-gates", description="Billa-Gates CLI.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, (help_text, _) in _COMMANDS.items():
        subparsers.add_parser(name, help=help_text, description=help_text)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    _COMMANDS[args.command][1](args)


if __name__ == "__main__":
    main()
