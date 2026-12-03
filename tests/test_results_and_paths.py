import json

import pytest

from garmin_everything_mcp import pathsel
from garmin_everything_mcp.results import budget, error_payload, redact, summarize


def test_redact_masks_personal_keys_recursively():
    data = {
        "email": "a@b.c", "userName": "a@b.c", "firstName": "A", "lastName": "B", "fullName": "A B",
        "displayName": "ab", "birthDate": "1990-01-01", "address": {"x": 1}, "phoneNumber": "1",
        "ownerFullName": "A B", "emailAddress": "z",
        "steps": 100, "nested": [{"displayName": "x", "value": 2}], "empty": None,
    }
    out = redact(data)
    for k in ("email", "userName", "firstName", "lastName", "fullName", "displayName", "birthDate",
              "address", "phoneNumber", "ownerFullName", "emailAddress"):
        assert out[k] == "[redacted]", k
    assert out["steps"] == 100 and out["nested"][0]["value"] == 2 and out["nested"][0]["displayName"] == "[redacted]"
    assert out["empty"] is None
    assert data["email"] == "a@b.c"  # input untouched
    assert redact({"activityName": "Run"})["activityName"] == "Run"


def test_budget_passes_small_and_summarises_large():
    small = {"a": [1, 2, 3]}
    assert json.loads(budget(small, 1000)) == small
    big = {"rows": [{"i": i, "label": "x" * 30} for i in range(2000)], "meta": {"k": "v"}}
    out = json.loads(budget(big, 5000))
    assert out["truncated"] is True and out["original_bytes"] > 5000
    assert out["summary"]["rows"]["len"] == 2000 and out["summary"]["rows"]["first"][0]["i"] == 0
    assert out["summary"]["meta"] == {"k": "v"}
    assert "garmin_raw_get" in out["hint"]
    assert len(budget(big, 5000)) <= 5000


def test_summarize_shapes():
    s = summarize({"a": list(range(10)), "b": {"c": "d" * 200}})
    assert s["a"]["_type"] == "list" and s["a"]["len"] == 10
    assert s["b"]["c"].endswith("...")


def test_error_payload_hints():
    e = error_payload(Exception("HTTP 404 Not Found"))
    assert e["error"].startswith("HTTP 404") and "404" in e["hint"]
    assert "garmin-mcp-auth" in error_payload(Exception("401 Unauthorized"))["hint"]
    assert "stalled" in error_payload(TimeoutError("x"))["hint"]


DOC = {"a": {"b": [{"c": 1, "d": "x"}, {"c": 2, "d": "y"}, {"c": 3}]}, "weird key": {"z": 9}, "list": [10, 20, 30]}


@pytest.mark.parametrize("path,expected", [
    ("a.b[0].c", 1),
    (".a.b[-1].c", 3),
    ("a.b[*].c", [1, 2, 3]),
    ("a.b[0:2]", [{"c": 1, "d": "x"}, {"c": 2, "d": "y"}]),
    ('"weird key".z', 9),
    ("list[1]", 20),
    ("", DOC),
    (None, DOC),
])
def test_jq_path_resolver(path, expected):
    assert pathsel.resolve(DOC, path) == expected


def test_jq_path_errors():
    with pytest.raises(pathsel.PathError):
        pathsel.resolve(DOC, "a.missing")
    with pytest.raises(pathsel.PathError):
        pathsel.resolve(DOC, "list[99]")
    with pytest.raises(pathsel.PathError):
        pathsel.resolve(DOC, "a[*]")


def test_pick_fields():
    assert pathsel.pick_fields({"a": 1, "b": 2, "c": 3}, "a, c") == {"a": 1, "c": 3}
    assert pathsel.pick_fields([{"a": 1, "b": 2}], ["b"]) == [{"b": 2}]
    assert pathsel.pick_fields({"a": 1}, None) == {"a": 1}


# --------------------------------------------------------------------------
# Compaction
# --------------------------------------------------------------------------

from garmin_everything_mcp.results import compact, finalize, is_noise_key  # noqa: E402


def test_compact_drops_empty_values_recursively_but_keeps_list_items():
    data = {"a": None, "b": "", "c": [], "d": {}, "e": {"f": None, "g": {}}, "h": 0, "i": False,
            "series": [[1, None], [2, 3.0]], "items": [{"x": None}, {"y": 1}], "keep": "v"}
    out = compact(data)
    assert out == {"h": 0, "i": False, "series": [[1, None], [2, 3.0]], "items": [{}, {"y": 1}], "keep": "v"}
    assert data["a"] is None and "f" in data["e"]  # input untouched


def test_compact_drops_noise_keys_and_uuids_unless_kept():
    data = {"activityId": 1, "userRoles": ["ROLE_A"], "userProfilePK": 1, "userProfilePk": 1, "userId": 2, "ownerId": 3,
            "ownerProfileImageUrlSmall": "u", "ownerProfileImageUrlMedium": "u", "ownerProfileImageUrlLarge": "u",
            "profileImageUrlLarge": "u", "activityUUID": "x", "snapshotUUID": "y", "uuid": "lower-stays",
            "summarizedDiveInfo": {"a": 1}, "privacy": {"typeKey": "private"}, "manufacturer": "GARMIN", "deviceId": 9}
    out = compact(data)
    assert out == {"activityId": 1, "uuid": "lower-stays", "deviceId": 9}
    kept = compact(data, keep_uuids=True)
    assert kept["activityUUID"] == "x" and kept["snapshotUUID"] == "y" and "userRoles" not in kept
    assert is_noise_key("fooUUID") and not is_noise_key("fooUUID", keep_uuids=True)
    assert is_noise_key("profileImageUrlSmall") and not is_noise_key("deviceId")


def test_compact_rounds_floats_and_preserves_epochs():
    data = {"f": 3.14159265, "neg": -0.00049, "i": 1700000000000, "epoch_ms_float": 1700000000000.0,
            "epoch_s_float": 1700000000.0, "frac_big": 1700000000.123456, "small_int_float": 2.0, "s": "1.23456"}
    out = compact(data)
    assert out["f"] == 3.142 and out["neg"] == -0.0 and out["s"] == "1.23456"
    assert out["i"] == 1700000000000 and isinstance(out["i"], int)
    assert out["epoch_ms_float"] == 1700000000000 and isinstance(out["epoch_ms_float"], int)
    assert out["epoch_s_float"] == 1700000000 and isinstance(out["epoch_s_float"], int)
    assert out["frac_big"] == 1700000000.123 and out["small_int_float"] == 2.0 and isinstance(out["small_int_float"], float)


def test_compact_never_returns_bare_empty_for_non_empty_input():
    assert compact({"result": None}) == {"result": None}
    assert compact({"a": {"b": None}, "x": 1.23456}) == {"x": 1.235}
    assert compact({}) == {} and compact([]) == []
    assert compact([None, {}]) == [None, {}]


def test_finalize_pipeline_order_and_flags():
    data = {"email": "a@b.c", "userRoles": ["x"], "v": 1.00049, "empty": None}
    out = json.loads(finalize(data))
    assert out == {"email": "[redacted]", "v": 1.0}
    out = json.loads(finalize(data, compact_on=False))
    assert out == {"email": "[redacted]", "userRoles": ["x"], "v": 1.00049, "empty": None}
    out = json.loads(finalize(data, redact_on=False, compact_on=False))
    assert out["email"] == "a@b.c"
    assert json.loads(finalize("metric")) == {"result": "metric"}
    assert json.loads(finalize(None)) == {"result": None}
    # compaction happens before the budget: a payload that is only noise fits without truncation
    big = {"userRoles": ["ROLE_" + str(i) for i in range(5000)], "steps": 10}
    assert json.loads(finalize(big, max_bytes=200)) == {"steps": 10}
