"""The three router tools of the ``compact`` profile.

Instead of registering one MCP tool per library method (hundreds of schemas in
every prompt), ``compact`` exposes:

* ``garmin_methods``   search the method table (name, group, short signature)
* ``garmin_describe``  full docstring and typed parameters of one method
* ``garmin_call``      invoke any method the profile allows, with the same
                       redaction, size budget and ``fields``/``jq_path``
                       projection as ``garmin_raw_get``

The same ``ToolSpec`` objects, write gating, overrides and result pipeline are
used as for the flat profiles, so capability is identical; only the number of
schemas the client has to carry changes.
"""

from __future__ import annotations

from typing import Any, Callable

from . import registry
from .pathsel import pick_fields, resolve

ROUTER_TOOLS = ("garmin_methods", "garmin_describe", "garmin_call")

Executor = Callable[..., Any]   # execute(spec, kwargs, fresh=False) -> raw result


class Router:
    """Pure logic behind the router tools (unit-testable without FastMCP)."""

    def __init__(self, callable_specs: list[registry.ToolSpec], infos: dict[str, registry.MethodInfo],
                 excluded: dict[str, str], execute: Executor, writes_enabled: bool = False):
        self.specs = {s.name: s for s in callable_specs}
        self.infos = infos
        self.excluded = excluded
        self.execute = execute
        self.writes_enabled = writes_enabled

    # -- garmin_methods ------------------------------------------------------
    def methods(self, search: str = "", group: str = "", limit: int = 40) -> dict[str, Any]:
        needle = (search or "").strip().lower()
        grp = (group or "").strip().lower()
        rows = []
        for spec in self.specs.values():
            if spec.kind == "write" and not self.writes_enabled:
                continue
            if grp and spec.group != grp:
                continue
            if needle and not (needle in spec.name.lower() or needle in spec.group.lower()
                               or needle in (spec.doc or "").lower()):
                continue
            row: dict[str, Any] = {"name": spec.name, "group": spec.group,
                                   "params": registry.param_signature(spec.params)}
            if spec.kind == "write":
                row["write"] = True
            rows.append(row)
        # exact / prefix name hits first, then alphabetical
        if needle:
            rows.sort(key=lambda r: (r["name"].lower() != needle, not r["name"].lower().startswith(needle),
                                     needle not in r["name"].lower(), r["name"]))
        limit = max(1, int(limit or 40))
        out: dict[str, Any] = {"total": len(rows), "returned": min(len(rows), limit), "methods": rows[:limit]}
        if len(rows) > limit:
            out["hint"] = "More matches than `limit`; narrow with `search` or `group`, or raise `limit`."
        if not rows:
            out["hint"] = ("No match. Try a shorter `search`, or list groups with garmin_coverage. "
                           f"Groups: {', '.join(registry.ALL_GROUPS)}.")
        return out

    # -- garmin_describe -----------------------------------------------------
    def describe(self, method: str) -> dict[str, Any]:
        name = (method or "").strip()
        spec = self.specs.get(name)
        if spec is not None:
            return {
                "name": spec.name, "group": spec.group, "kind": spec.kind, "callable": True,
                "signature": registry.param_signature(spec.params),
                "params": registry.describe_params(spec.params),
                "doc": spec.full_doc or spec.doc or "",
                "overridden": spec.overridden,
            }
        info = self.infos.get(name)
        if info is not None:
            reason = self.excluded.get(name) or info.skip_reason or "not callable in this profile"
            return {
                "name": info.name, "group": info.group, "kind": info.kind, "callable": False, "reason": reason,
                "signature": registry.param_signature(info.params), "params": registry.describe_params(info.params),
                "doc": info.full_doc or info.doc,
            }
        raise KeyError(self._unknown(name))

    # -- garmin_call ---------------------------------------------------------
    def call(self, method: str, args: dict[str, Any] | None = None, fields: str | None = None,
             jq_path: str | None = None, fresh: bool = False) -> Any:
        name = (method or "").strip()
        spec = self.specs.get(name)
        if spec is None:
            if name in self.infos:
                reason = self.excluded.get(name) or self.infos[name].skip_reason or "not callable in this profile"
                raise PermissionError(f"method {name!r} is not callable: {reason}")
            raise KeyError(self._unknown(name))
        args = dict(args or {})
        if not isinstance(args, dict):
            raise TypeError("args must be a JSON object of parameter name -> value")
        problems = registry.validate_args(spec, args)
        if problems:
            raise ValueError(f"{name}({registry.param_signature(spec.params)}): " + "; ".join(problems))
        result = self.execute(spec, args, fresh=fresh)
        result = resolve(result, jq_path)
        return pick_fields(result, fields)

    def keeps_uuids(self, method: Any) -> bool:
        spec = self.specs.get(str(method or "").strip())
        return spec is not None and registry.uuid_sensitive(spec)

    def _unknown(self, name: str) -> str:
        pool = set(self.specs) | set(self.infos)
        close = registry.closest_names(name, pool)
        return f"unknown method {name!r}; closest: {close}. Use garmin_methods(search=...) to find the right name."


def register_router(app: Any, router: Router, add: Callable[..., None]) -> list[str]:
    """Register the three router tools through the shared ``add`` helper."""

    def garmin_methods(search: str = "", group: str = "", limit: int = 40) -> Any:
        """Search the Garmin method table for garmin_call: returns {name, group, params} rows matched
        case-insensitively on name, group or docstring. Use garmin_describe(method) for details."""
        return router.methods(search, group, limit)

    def garmin_describe(method: str) -> Any:
        """Full docstring, typed parameters (name, type, required, default), group and read/write kind
        of one library method, so garmin_call can be made with the right arguments."""
        return router.describe(method)

    def garmin_call(method: str, args: dict[str, Any] | None = None, fields: str | None = None,
                    jq_path: str | None = None, fresh: bool = False) -> Any:
        """Call any garminconnect method by name with `args` as a JSON object (see garmin_methods /
        garmin_describe). Same redaction and size budget as every other tool; `fields` keeps only the
        listed top-level keys, `jq_path` picks a sub-tree (a.b[0].c, items[*].value, items[0:5]).
        Read results are cached for a few minutes; `fresh=true` forces a new request."""
        return router.call(method, args, fields, jq_path, fresh)

    add(garmin_methods, compact=False)
    add(garmin_describe, compact=False)
    add(garmin_call, keep_uuids=lambda kw: router.keeps_uuids(kw.get("method")))
    return list(ROUTER_TOOLS)
