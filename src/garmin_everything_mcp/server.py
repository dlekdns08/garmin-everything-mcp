"""FastMCP server: reflection-generated tools + hand-written extras."""

from __future__ import annotations

import argparse
import os
import sys
from importlib import metadata
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import __version__, registry, router, tools_extra
from .cache import TTLCache
from .client import GarminSession
from .config import Settings
from .results import error_payload, finalize, to_json
from .tools_extra import ServerState

VALID_TRANSPORTS = ("stdio", "streamable-http", "sse")


def library_version() -> str:
    try:
        return metadata.version("garminconnect")
    except metadata.PackageNotFoundError:  # pragma: no cover
        return "unknown"


def make_executor(session: GarminSession):
    """Return ``execute(spec, mcp_kwargs) -> raw result`` shared by flat tools and garmin_call."""

    def execute(spec: registry.ToolSpec, kwargs: dict[str, Any], fresh: bool = False) -> Any:
        args, kw = registry.bind_call_args(spec, kwargs)
        if spec.override_fn is not None:
            return spec.override_fn(session.get(), *args, **kw)   # downloads: never cached
        return session.call(spec.method, *args, fresh=fresh, **kw)

    return execute


def make_invoker(session: GarminSession, settings: Settings, execute=None):
    """Return the function that executes an auto-generated ToolSpec and returns JSON text."""
    execute = execute or make_executor(session)

    def invoke(spec: registry.ToolSpec, kwargs: dict[str, Any]) -> str:
        try:
            return finalize(execute(spec, kwargs), redact_on=settings.redact, compact_on=settings.compact,
                            keep_uuids=registry.uuid_sensitive(spec), max_bytes=settings.max_bytes)
        except Exception as exc:  # noqa: BLE001 - tools never crash the server
            return to_json(error_payload(exc, tool=spec.name))

    return invoke


def build_app(settings: Settings | None = None, session: GarminSession | None = None,
              garmin_cls: type | None = None) -> tuple[FastMCP, ServerState]:
    """Create the FastMCP app with all tools registered. Pure apart from imports."""
    settings = settings or Settings.from_env()
    session = session or GarminSession()
    if session.cache is None:
        session.cache = TTLCache(ttl=settings.cache_ttl)
    if garmin_cls is None:
        from garminconnect import Garmin as garmin_cls  # noqa: N813

    infos = registry.introspect(garmin_cls)
    specs = registry.build_specs(garmin_cls, infos)
    selection = registry.select_tools(
        specs, settings.profile, writes_enabled=settings.writes_enabled,
        enabled=settings.enabled_tools, disabled=settings.disabled_tools, groups=settings.groups,
    )

    app = FastMCP("Garmin Everything", host=settings.host, port=settings.port)
    execute = make_executor(session)
    invoke = make_invoker(session, settings, execute)
    state = ServerState(settings=settings, library_version=library_version())
    state.total_methods = len(infos)
    state.read_methods = sum(1 for i in infos.values() if i.kind == "read")
    state.write_methods = len(infos) - state.read_methods
    state.skipped = {n: i.skip_reason for n, i in infos.items() if i.skip_reason}
    state.wrapped_by_garmin_mcp = len(registry.garmin_mcp_wrapped() & set(infos))
    state.excluded = selection.excluded
    for info in infos.values():
        g = state.groups_total.setdefault(info.group, {"library_read": 0, "library_write": 0})
        g["library_read" if info.kind == "read" else "library_write"] += 1

    if settings.profile == "compact":
        # No flat tools: every selected method is reachable through garmin_call.
        state.callable_methods = [{"name": s.name, "group": s.group, "kind": s.kind} for s in selection.selected]
    else:
        for spec in selection.selected:
            fn = registry.make_tool_function(spec, invoke)
            ann = ToolAnnotations(readOnlyHint=spec.read_only, destructiveHint=not spec.read_only, openWorldHint=True)
            app.add_tool(fn, name=spec.name, description=spec.description, annotations=ann, structured_output=False)
            state.registered_auto.append({"name": spec.name, "group": spec.group, "kind": spec.kind})

    state.registered_extra = tools_extra.register_tools(app, session, settings, state)
    if settings.profile == "compact":
        rt = router.Router(selection.selected, infos, selection.excluded, execute,
                           writes_enabled=settings.writes_enabled)
        add = tools_extra.make_adder(app, settings, state.registered_router)
        router.register_router(app, rt, add)
    return app, state


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="garmin-everything-mcp", description="The other 70% of your Garmin, as MCP tools.")
    p.add_argument("--transport", choices=VALID_TRANSPORTS, default=None,
                   help="stdio (default) | streamable-http | sse (env GARMIN_EVERYTHING_TRANSPORT)")
    p.add_argument("--host", default=None, help="bind address for HTTP transports (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=None, help="port for HTTP transports (default 8001)")
    p.add_argument("--profile", choices=registry.PROFILES, default=None,
                   help="compact (default: 8 tools + garmin_call router) | extras | all | full "
                        "(env GARMIN_EVERYTHING_PROFILE)")
    p.add_argument("--version", action="version", version=f"garmin-everything-mcp {__version__}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if sys.platform == "win32":  # keep JSON-RPC newlines intact
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, newline="\n")
    try:
        settings = Settings.from_env()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    if args.profile:
        settings.profile = args.profile
    if args.transport:
        settings.transport = args.transport
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    if settings.transport not in VALID_TRANSPORTS:
        print(f"Invalid transport {settings.transport!r}; expected one of {VALID_TRANSPORTS}", file=sys.stderr)
        sys.exit(1)
    if settings.profile == "full" and not settings.writes_enabled:
        print("Profile 'full' selected but GARMIN_EVERYTHING_WRITES is not set: write tools stay hidden.", file=sys.stderr)

    app, state = build_app(settings)
    n_auto, n_extra, n_router = len(state.registered_auto), len(state.registered_extra), len(state.registered_router)
    shape = (f"{n_extra} hand-written + {n_router} router tools ({len(state.callable_methods)} methods via garmin_call)"
             if n_router else f"{n_auto} auto-generated + {n_extra} hand-written tools")
    print(
        f"garmin-everything-mcp {__version__} | garminconnect {state.library_version} | profile={settings.profile} | "
        f"{shape} | redact={'on' if settings.redact else 'off'} | "
        f"tokens={os.getenv('GARMINTOKENS') or '~/.garminconnect'}",
        file=sys.stderr,
    )
    if settings.enabled_tools or settings.disabled_tools:
        known = {s.lower() for s in state.excluded} | {t["name"].lower() for t in state.registered_auto}
        known |= {n.lower() for n in state.registered_extra} | {t["name"].lower() for t in state.callable_methods}
        unknown = sorted({n.lower() for n in settings.enabled_tools | settings.disabled_tools} - known)
        if unknown:
            print(f"Tool filter: name(s) not found and ignored: {', '.join(unknown)}", file=sys.stderr)
    if settings.transport != "stdio":
        print(f"Serving MCP over {settings.transport} on {settings.host}:{settings.port}", file=sys.stderr)
    app.run(transport=settings.transport)


if __name__ == "__main__":
    main()
