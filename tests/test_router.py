"""garmin_methods / garmin_describe / garmin_call through the FastMCP app (fake Garmin, no network)."""

import json

import pytest

from garmin_everything_mcp import registry as R
from garmin_everything_mcp.config import Settings
from garmin_everything_mcp.server import build_app
from tests.conftest import FakeGarmin


async def call(app, name, **args):
    res = await app.call_tool(name, args)
    return json.loads(res[0].text)


@pytest.fixture
def compact(fake_garmin, session, wrapped, foreign, monkeypatch):
    monkeypatch.setattr("garmin_everything_mcp.registry.garmin_mcp_wrapped", lambda: wrapped)
    monkeypatch.setattr("garmin_everything_mcp.registry.garmin_mcp_tool_names", lambda: foreign)

    def make(**kw):
        return build_app(Settings(**({"profile": "compact"} | kw)), session, garmin_cls=FakeGarmin)
    return make


def test_compact_is_the_default_profile():
    assert Settings().profile == "compact"
    assert Settings.from_env({}).profile == "compact"
    assert R.PROFILES[0] == "compact"


async def test_compact_registers_only_hand_written_and_router_tools(compact):
    app, state = compact()
    names = sorted(t.name for t in await app.list_tools())
    assert names == sorted([
        "garmin_raw_get", "garmin_endpoint_catalog", "garmin_activity_timeseries", "garmin_sleep_detail",
        "garmin_daily_range", "garmin_intraday", "garmin_export", "garmin_coverage",
        "garmin_methods", "garmin_describe", "garmin_call",
    ])
    assert state.registered_auto == [] and state.router_available
    # every read method (including the ones garmin_mcp wraps) is callable, writes are not
    callable_names = {m["name"] for m in state.callable_methods}
    assert {"get_sleep_data", "get_hrv_data", "get_activities", "download_activity"} <= callable_names
    assert "add_weigh_in" not in callable_names
    assert "GARMIN_EVERYTHING_WRITES" in state.excluded["add_weigh_in"]


async def test_garmin_methods_search_group_limit(compact):
    app, _ = compact()
    out = await call(app, "garmin_methods", search="sleep")
    assert out["total"] == 1 and out["methods"][0] == {"name": "get_sleep_data", "group": "sleep", "params": "cdate: str"}
    out = await call(app, "garmin_methods", search="LACTATE")      # case-insensitive on docstring/name
    assert out["methods"][0]["name"] == "get_lactate_threshold"
    assert out["methods"][0]["params"] == "latest: bool = True, start_date: str | None = None"
    out = await call(app, "garmin_methods", group="activities")
    assert {m["name"] for m in out["methods"]} >= {"get_activities", "search_activities", "get_last_activity"}
    assert all(m["group"] == "activities" for m in out["methods"])
    out = await call(app, "garmin_methods", limit=2)
    assert out["returned"] == 2 and out["total"] > 2 and "hint" in out
    out = await call(app, "garmin_methods", search="zzz-nothing")
    assert out["total"] == 0 and "hint" in out
    # write methods are hidden unless writes are enabled
    assert all("write" not in m for m in (await call(app, "garmin_methods"))["methods"])


async def test_garmin_methods_lists_writes_only_when_enabled(compact):
    app, _ = compact(writes_enabled=True)
    out = await call(app, "garmin_methods", search="weigh")
    assert out["methods"][0] == {"name": "add_weigh_in", "group": "weight", "params": "weight: float, unitKey: str = 'kg'", "write": True}


async def test_garmin_describe(compact):
    app, _ = compact()
    out = await call(app, "garmin_describe", method="get_sleep_data")
    assert out["callable"] and out["kind"] == "read" and out["group"] == "sleep"
    assert "Longer description" in out["doc"]            # full docstring, not just the first paragraph
    assert out["params"] == [{"name": "cdate", "type": "str", "required": True, "description": "Date as YYYY-MM-DD."}]
    out = await call(app, "garmin_describe", method="get_activities")
    p = {q["name"]: q for q in out["params"]}
    assert p["limit"] == {"name": "limit", "type": "int", "required": False, "default": 20}
    assert p["activitytype"]["type"] == "str | None" and p["activitytype"]["default"] is None
    out = await call(app, "garmin_describe", method="add_weigh_in")
    assert out["callable"] is False and "GARMIN_EVERYTHING_WRITES" in out["reason"]
    out = await call(app, "garmin_describe", method="login")
    assert out["callable"] is False and "session" in out["reason"]
    out = await call(app, "garmin_describe", method="get_sleep_dat")
    assert "error" in out and "get_sleep_data" in out["error"]


async def test_garmin_call_invokes_redacts_and_projects(compact, fake_garmin):
    app, _ = compact()
    out = await call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"})
    assert out["dailySleepDTO"]["sleepTimeSeconds"] == 25000 and out["fullName"] == "[redacted]"
    assert fake_garmin.calls[-1] == ("get_sleep_data", ("2026-01-01",), {})
    out = await call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"}, jq_path="dailySleepDTO.calendarDate")
    assert out == {"result": "2026-01-01"}
    out = await call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"}, fields="fullName")
    assert out == {"fullName": "[redacted]"}
    out = await call(app, "garmin_call", method="get_unit_system")
    assert out == {"result": "metric"}
    # renamed parameter and splatted kwargs work exactly like the flat tools
    out = await call(app, "garmin_call", method="get_race_predictions", args={"type": "5K"})
    assert out["_type"] == "5K"
    out = await call(app, "garmin_call", method="search_activities", args={"filters": {"activityType": "running"}})
    assert out == [{"activityType": "running"}]
    # overrides (download_*) are reachable too
    out = await call(app, "garmin_call", method="get_full_name")
    assert out == {"fullName": "[redacted]"}


async def test_garmin_call_errors(compact):
    app, _ = compact()
    out = await call(app, "garmin_call", method="get_slep_data", args={"cdate": "x"})
    assert out["type"] == "KeyError" and "get_sleep_data" in out["error"] and "closest" in out["error"]
    out = await call(app, "garmin_call", method="get_sleep_data")
    assert out["type"] == "ValueError" and "missing required" in out["error"] and "cdate" in out["error"]
    out = await call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01", "bogus": 1})
    assert "unknown argument" in out["error"] and "cdate" in out["error"]
    out = await call(app, "garmin_call", method="get_activities", args={"limit": "ten"})
    assert "should be int" in out["error"]
    out = await call(app, "garmin_call", method="login")
    assert out["type"] == "PermissionError" and "session" in out["error"]


async def test_garmin_call_write_gating(compact, fake_garmin):
    app, _ = compact()
    out = await call(app, "garmin_call", method="add_weigh_in", args={"weight": 70})
    assert out["type"] == "PermissionError" and "GARMIN_EVERYTHING_WRITES" in out["error"]
    assert not any(c[0] == "add_weigh_in" for c in fake_garmin.calls)
    app, _ = compact(writes_enabled=True)
    out = await call(app, "garmin_call", method="add_weigh_in", args={"weight": 70})
    assert out == {"added": 70} and fake_garmin.calls[-1] == ("add_weigh_in", (70,), {"unitKey": "kg"})


async def test_garmin_call_size_budget(compact):
    app, _ = compact(max_bytes=4000)
    out = await call(app, "garmin_call", method="get_big", args={"n": 3000})
    assert out["truncated"] is True and out["summary"]["len"] == 3000


async def test_coverage_reports_router(compact, fake_garmin, session, wrapped, foreign):
    app, state = compact()
    out = await call(app, "garmin_coverage")
    assert out["profile"] == "compact" and out["router"]["available"] is True
    assert out["router"]["tools"] == ["garmin_methods", "garmin_describe", "garmin_call"]
    assert out["router"]["callable_methods"] == len(state.callable_methods) > 0
    assert out["tools_registered"] == 11 and out["auto_generated_tools"] == 0
    assert out["per_group"]["sleep"]["callable"] == 1
    app, _ = build_app(Settings(profile="extras"), session, garmin_cls=FakeGarmin)
    out = await call(app, "garmin_coverage")
    assert out["router"]["available"] is False and "garmin_methods" not in {t.name for t in await app.list_tools()}


def test_router_helpers():
    assert R.type_name(str) == "str" and R.type_name(list[int]) == "list[int]"
    assert R.type_name(str | None) == "str | None" and R.type_name(dict[str, object]) == "dict[str, object]"
    assert R.closest_names("get_sleep_dat", ["get_sleep_data", "get_steps_data", "get_hrv_data", "a", "b", "c"])[0] == "get_sleep_data"
    assert len(R.closest_names("x", ["a", "b", "c", "d", "e", "f"])) == 5
    specs = {s.name: s for s in R.build_specs(FakeGarmin)}
    assert R.validate_args(specs["get_activities"], {"start": 0, "limit": 5}) == []
    assert R.validate_args(specs["get_activities"], {"activitytype": None}) == []
    assert R.validate_args(specs["add_weigh_in"], {"weight": 70}) == []            # int accepted for float
    assert R.validate_args(specs["add_weigh_in"], {"weight": True})               # bool is not a number
    assert R.validate_args(specs["search_activities"], {"filters": {"a": 1}}) == []
