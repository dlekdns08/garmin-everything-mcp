"""TTL cache: unit behaviour and integration through GarminSession / the tools."""

import json

from garmin_everything_mcp.cache import MISS, TTLCache, make_key
from garmin_everything_mcp.client import GarminSession
from garmin_everything_mcp.config import Settings
from garmin_everything_mcp.server import build_app
from tests.conftest import FakeGarmin


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_cache_hit_miss_ttl_and_stats():
    clock = Clock()
    c = TTLCache(ttl=10, maxsize=4, clock=clock)
    k = make_key("get_x", ("a",), {"b": 1})
    assert c.get(k) is MISS
    c.set(k, {"v": [1, 2]})
    assert c.get(k) == {"v": [1, 2]}
    clock.t += 9.9
    assert c.get(k) == {"v": [1, 2]}
    clock.t += 0.2
    assert c.get(k) is MISS                      # expired
    assert c.stats() == {"enabled": True, "ttl_s": 10.0, "maxsize": 4, "entries": 0, "hits": 2, "misses": 2}


def test_cache_key_is_order_insensitive_for_kwargs():
    assert make_key("m", (1,), {"a": 1, "b": 2}) == make_key("m", (1,), {"b": 2, "a": 1})
    assert make_key("m", (1,), {}) != make_key("m", (2,), {})


def test_cache_lru_eviction_and_isolation():
    c = TTLCache(ttl=100, maxsize=2)
    c.set("a", 1)
    c.set("b", 2)
    assert c.get("a") == 1                        # touch a -> b is now least recent
    c.set("c", 3)
    assert c.get("b") is MISS and c.get("a") == 1 and c.get("c") == 3 and len(c) == 2
    value = {"nested": [1]}
    c.set("d", value)
    got = c.get("d")
    got["nested"].append(2)
    value["nested"].append(3)
    assert c.get("d") == {"nested": [1]}          # neither caller nor source mutation leaks in


def test_cache_disabled_when_ttl_zero():
    c = TTLCache(ttl=0)
    c.set("a", 1)
    assert c.get("a") is MISS and not c.enabled and len(c) == 0


def test_session_caches_reads_bypasses_with_fresh_and_invalidates_on_write(fake_garmin):
    clock = Clock()
    cache = TTLCache(ttl=300, clock=clock)
    session = GarminSession(factory=lambda: fake_garmin, timeout=0, cache=cache)
    n0 = len(fake_garmin.calls)
    assert session.call("get_sleep_data", "2026-01-01")["dailySleepDTO"]["calendarDate"] == "2026-01-01"
    session.call("get_sleep_data", "2026-01-01")
    assert len(fake_garmin.calls) == n0 + 1 and cache.hits == 1
    session.call("get_sleep_data", "2026-01-02")                    # different args -> miss
    assert len(fake_garmin.calls) == n0 + 2
    session.call("get_sleep_data", "2026-01-01", fresh=True)        # bypass and refresh
    assert len(fake_garmin.calls) == n0 + 3
    clock.t += 301
    session.call("get_sleep_data", "2026-01-01")                    # expired
    assert len(fake_garmin.calls) == n0 + 4
    assert len(cache) >= 1
    session.call("add_weigh_in", 70)                                # write -> whole cache cleared
    assert len(cache) == 0 and fake_garmin.calls[-1][0] == "add_weigh_in"
    session.call("get_sleep_data", "2026-01-01")
    assert len(fake_garmin.calls) == n0 + 6
    # connectapi is a read and is cached with its params in the key
    session.connectapi("/x", params={"a": 1})
    session.connectapi("/x", params={"a": 1})
    session.connectapi("/x", params={"a": 2})
    assert sum(1 for c in fake_garmin.calls if c[0] == "connectapi") == 2
    # exceptions are not cached
    boom = {"n": 0}

    def flaky(cdate):
        boom["n"] += 1
        if boom["n"] == 1:
            raise RuntimeError("once")
        return {"ok": True}
    fake_garmin.get_hrv_data = flaky
    try:
        session.call("get_hrv_data", "d")
    except RuntimeError:
        pass
    assert session.call("get_hrv_data", "d") == {"ok": True} and boom["n"] == 2


def test_settings_cache_ttl_from_env():
    assert Settings.from_env({}).cache_ttl == 300
    assert Settings.from_env({"GARMIN_EVERYTHING_CACHE_TTL": "0"}).cache_ttl == 0
    assert Settings.from_env({"GARMIN_EVERYTHING_CACHE_TTL": "42.5"}).cache_ttl == 42.5
    assert Settings.from_env({"GARMIN_EVERYTHING_CACHE_TTL": "junk"}).cache_ttl == 300
    assert Settings.from_env({"GARMIN_EVERYTHING_CACHE_TTL": "-5"}).cache_ttl == 0


async def _call(app, name, **args):
    res = await app.call_tool(name, args)
    return json.loads(res[0].text)


async def test_fresh_flag_through_tools(fake_garmin, monkeypatch):
    monkeypatch.setattr("garmin_everything_mcp.registry.garmin_mcp_wrapped", lambda: set())
    monkeypatch.setattr("garmin_everything_mcp.registry.garmin_mcp_tool_names", lambda: set())
    session = GarminSession(factory=lambda: fake_garmin, timeout=0)
    app, _ = build_app(Settings(profile="compact", cache_ttl=300), session, garmin_cls=FakeGarmin)
    assert session.cache is not None and session.cache.ttl == 300
    n0 = len(fake_garmin.calls)
    await _call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"})
    await _call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"})
    assert len(fake_garmin.calls) == n0 + 1
    await _call(app, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-01"}, fresh=True)
    assert len(fake_garmin.calls) == n0 + 2
    # the hand-written tools accept fresh too
    fake_garmin.connectapi = lambda path, **kw: [{"calendarDate": "2026-01-01", "value": 1}]
    tools = {t.name: t for t in await app.list_tools()}
    for name in ("garmin_daily_range", "garmin_intraday", "garmin_sleep_detail", "garmin_activity_timeseries", "garmin_call"):
        assert tools[name].inputSchema["properties"]["fresh"] == {"default": False, "title": "Fresh", "type": "boolean"}, name
    out = await _call(app, "garmin_daily_range", metric="sleep_score", start="2026-01-01", end="2026-01-02")
    assert out["rows"] == 1
    assert (await _call(app, "garmin_coverage"))["cache"]["hits"] >= 1
    # TTL 0 -> session gets a disabled cache and every call goes out
    session2 = GarminSession(factory=lambda: fake_garmin, timeout=0)
    app2, _ = build_app(Settings(profile="compact", cache_ttl=0), session2, garmin_cls=FakeGarmin)
    n1 = len(fake_garmin.calls)
    await _call(app2, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-03"})
    await _call(app2, "garmin_call", method="get_sleep_data", args={"cdate": "2026-01-03"})
    assert (await _call(app2, "garmin_coverage"))["cache"]["enabled"] is False
    assert len(fake_garmin.calls) == n1 + 2
