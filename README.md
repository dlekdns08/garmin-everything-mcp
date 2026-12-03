<h1 align="center">garmin-everything-mcp</h1>

<p align="center"><strong>The other 70% of your Garmin.</strong></p>

<p align="center">
An MCP server that exposes <em>everything</em> in Garmin Connect that
<a href="https://github.com/Taxuspt/garmin_mcp">garmin_mcp</a> does not.
Run it <strong>side by side</strong> with garmin_mcp: it adds hundreds of tools without duplicating a single name.
</p>

<p align="center">
<code>garminconnect 0.3.20: 348 methods | garmin_mcp covers 109 | garmin-everything-mcp adds 178 (extras) / 265 (all) / 338 (full) auto-generated tools + 8 hand-written</code><br>
<code>default profile `compact`: 11 tools, ~8 KB of schema (~2k tokens), every one of the 265 read methods reachable through garmin_call</code>
</p>

---

[garmin_mcp](https://github.com/Taxuspt/garmin_mcp) is excellent, but it hand-wraps **105** calls of the
[python-garminconnect](https://github.com/cyberjunky/python-garminconnect) library, pinned at 0.3.2.
The library is now at **0.3.20 with 348 public methods**: sleep need and skin temperature, HRV baselines,
training load balance, ECG, glucose, health snapshots, jet lag, race predictions, power curves, one-rep max,
gear, courses, calendars, reports, golf, menstrual health, and dozens of daily/weekly/monthly *range* endpoints.

This server does not hand-wrap anything. It **introspects `garminconnect.Garmin` at startup** and turns every
public method into an MCP tool: name, typed parameters, defaults and docstring come straight from the library.
When python-garminconnect gains a method, this server gains a tool. A shipped list of what garmin_mcp already
provides keeps the two servers disjoint, and eight hand-written tools do what reflection cannot: compact ranges,
downsampled time series, a raw endpoint escape hatch, and an offline export.

Hundreds of tool schemas are expensive to carry in every prompt, so the **default profile is `compact`**: the eight
hand-written tools plus three routers (`garmin_methods`, `garmin_describe`, `garmin_call`) that reach every library
method without registering a schema for each. Flat profiles (`extras`, `all`, `full`) remain for clients that want
one tool per method.

## Highlights

- **Cheap in context by default**: the `compact` profile costs ~2k tokens of tool schema instead of ~20k (`extras`)
  or ~38k (`full`), with no loss of capability: `garmin_call` runs any method the profile allows.
- **Reflection-generated tools**: 178 read-only flat tools in `extras`, 265 in `all`, 338 with writes.
  See [docs/COVERAGE.md](docs/COVERAGE.md) for the full 348-row matrix.
- **Zero duplicates with garmin_mcp**: the `extras` profile excludes every method and tool name garmin_mcp registers;
  `compact` never clashes because its tools are all `garmin_*`.
- **8 hand-written power tools**: `garmin_daily_range`, `garmin_activity_timeseries`, `garmin_sleep_detail`,
  `garmin_intraday`, `garmin_raw_get`, `garmin_endpoint_catalog`, `garmin_export`, `garmin_coverage`.
- **Compact responses**: nulls, empty containers, account plumbing (`userRoles`, avatar URLs, UUIDs, ...) are dropped
  and floats rounded before the 60 KB size budget summarises what is still too big; a real `get_last_activity` shrinks
  from 6.1 KB to 3.8 KB, a 1 MB activity detail becomes a 4 KB columnar series.
- **Fast**: a 5-minute in-memory cache for read calls (`fresh=true` to bypass) and concurrent chunk fetching in
  `garmin_daily_range` / `garmin_export` (60 days of a daily metric in ~0.3 s instead of 1.2 s).
- **Privacy by default**: email, names, birth date, address and phone fields are redacted recursively.
- **Write-safe by default**: every `add_/create_/delete_/update_/set_/upload_/...` method stays hidden unless you
  opt in twice (`profile=full` **and** `GARMIN_EVERYTHING_WRITES=1`). Tools carry MCP `readOnlyHint` annotations.
- **Same auth as garmin_mcp**: authenticate once with `garmin-mcp-auth`; both servers read `~/.garminconnect`.

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
# 1. Authenticate once (this is garmin_mcp's auth tool; tokens land in ~/.garminconnect)
uvx --python 3.12 --from git+https://github.com/Taxuspt/garmin_mcp garmin-mcp-auth

# 2. Run the server (stdio)
uvx --python 3.12 --from git+https://github.com/dlekdns08/garmin-everything-mcp garmin-everything-mcp
```

The server never prompts for credentials and never stores anything but what the library already keeps.

## The composition recipe: run both servers

Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`) or any MCP client:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": ["--python", "3.12", "--from", "git+https://github.com/Taxuspt/garmin_mcp", "garmin-mcp"]
    },
    "garmin-everything": {
      "command": "uvx",
      "args": ["--python", "3.12", "--from", "git+https://github.com/dlekdns08/garmin-everything-mcp", "garmin-everything-mcp"],
      "env": {
        "GARMIN_EVERYTHING_PROFILE": "compact"
      }
    }
  }
}
```

Claude Code:

```bash
claude mcp add garmin -- uvx --python 3.12 --from git+https://github.com/Taxuspt/garmin_mcp garmin-mcp
claude mcp add garmin-everything -- \
  uvx --python 3.12 --from git+https://github.com/dlekdns08/garmin-everything-mcp garmin-everything-mcp
```

`compact` is the default, so the `env` block is optional; its 11 tools are all named `garmin_*`, so nothing clashes
with garmin_mcp. Want one flat tool per method instead? Set `GARMIN_EVERYTHING_PROFILE=extras` (only the methods
garmin_mcp lacks, no duplicate names) or `all` (every read method, drop garmin_mcp; you lose its workout builders and
FIT parsing, which are not library methods).

## Profiles and what they cost

Measured over stdio with `scripts/measure_context.py` (`tools/list` payload, tokens estimated as bytes / 4;
`full` measured with `GARMIN_EVERYTHING_WRITES=1`):

| profile | tools | schema KB | est. tokens | what is registered |
|---|---:|---:|---:|---|
| `compact` (default) | 11 | 8.1 | ~2.1k | 8 hand-written tools + `garmin_methods`, `garmin_describe`, `garmin_call`; every read method callable, writes with `GARMIN_EVERYTHING_WRITES=1` |
| `extras` | 186 | 78.0 | ~20.0k | 178 flat read tools garmin_mcp does not provide + 8 hand-written |
| `all` | 273 | 113.6 | ~29.1k | 265 flat read tools + 8 hand-written |
| `full` | 346 | 150.0 | ~38.4k | `all` + 73 write tools (needs `GARMIN_EVERYTHING_WRITES=1`) |

Before this release `extras` was the default and measured 96 KB / ~24.6k tokens; shorter auto-generated descriptions
(first docstring sentence, no duplicated signature) account for the drop to 78 KB.

**Choose a flat profile when** the client cannot do a two-step lookup well (some small models), when you want the
model to see every method name up-front for discoverability, when you rely on `GARMIN_ENABLED_TOOLS`-style allowlists
to expose a handful of specific methods, or when another system inspects tool schemas (gateways, tool search, audit
logs). **Stay on `compact` when** context cost matters or the conversation touches a wide range of methods: the
model searches with `garmin_methods(search="hrv")`, checks parameters with `garmin_describe`, and calls with
`garmin_call(method="get_hrv_data", args={"cdate": "2026-01-10"})`. Both paths share the same executor, redaction,
compaction, cache, size budget and write gating.

## The hand-written tools

| Tool | What it does |
|---|---|
| `garmin_daily_range(metric, start, end)` | One compact row per day for `sleep_score, sleep, body_battery, resting_hr, stress, steps, steps_monthly, floors, hydration, respiration, intensity_minutes, hrv, calories_weekly, vo2max_weekly, weight`. Uses the verified range endpoints, chunked in 28-day windows: 60 days of resting HR is 3 calls and 5 KB, not 60 calls. |
| `garmin_activity_timeseries(activity_id, metrics, points)` | Maps `metricDescriptors` to columns and downsamples `activityDetailMetrics` to N points (uniform stride, timestamps kept). 1,188 samples / 990 KB becomes 50 points / 3.7 KB. `metrics="all"` for every descriptor. |
| `garmin_sleep_detail(date, include, points)` | The sleep sub-objects garmin_mcp drops: sleep need and next-night need, naps, skin-temperature deviation, breathing disruptions, HRV series + status, movement, restless moments, body battery, heart rate, stress, respiration. |
| `garmin_intraday(date, kind, points)` | Downsampled intraday series: `heart_rate` (2-min bpm), `steps_epochs` (15-min), `movement` (1-min), `respiration`, `stress`, `body_battery`, `spo2`. Scalars come back as `summary`. |
| `garmin_raw_get(path, params, fields, jq_path)` | GET any Connect API path. `{dn}` becomes your display name. `fields` keeps top-level keys, `jq_path` picks a sub-tree (`a.b[0].c`, `items[*].value`, `items[0:5]`), no jq binary needed. |
| `garmin_endpoint_catalog(search)` | 54 paths verified against a real account plus ~270 path templates extracted from the library source by `scripts/gen_endpoints.py`, with notes on which were verified and which returned 404 for the probing account. |
| `garmin_export(start, end, out_dir, metrics)` | Writes one JSONL file per metric (one line per day) to `~/.cache/garmin-everything-mcp/export`, four days in flight with 0.3 s pacing per worker. Read-only against Garmin; redaction applies. Returns a manifest. |
| `garmin_coverage()` | Live matrix: library version, profile, router availability, cache stats, tools per group, what garmin_mcp covers, what was excluded and why. |

`garmin_daily_range`, `garmin_intraday`, `garmin_sleep_detail` and `garmin_activity_timeseries` accept `fresh=true`
to bypass the response cache.

The three router tools of the `compact` profile:

| Tool | What it does |
|---|---|
| `garmin_methods(search, group, limit)` | Searchable method table: `{name, group, params}` rows matched case-insensitively on name, group or docstring. Write methods appear only when `GARMIN_EVERYTHING_WRITES=1`. |
| `garmin_describe(method)` | Full docstring, typed parameters (name, type, required, default), group, read/write, and whether the method is callable in this profile (and why not). |
| `garmin_call(method, args, fields, jq_path, fresh)` | Runs any method the profile allows with `args` as a JSON object. Arguments are validated against the signature first (missing/unknown/wrong type give a clear error, unknown names list the 5 closest). Same redaction, compaction, cache and size budget as every other tool; `fields` and `jq_path` project the result exactly as in `garmin_raw_get`. |

```text
garmin_methods(search="running")
-> {"total":8,"returned":8,"methods":[{"name":"get_running_economy","group":"metrics","params":"cdate: str | None = None"}, ...]}

garmin_call(method="get_daily_heart_rate_stats", args={"start":"2026-01-05","end":"2026-01-11"}, jq_path="[*].values.restingHR")
-> [52,51,53,50,54,52,51]

garmin_call(method="get_runnin_economy")
-> {"error":"unknown method 'get_runnin_economy'; closest: ['get_running_economy', 'get_running_economy_range', ...]", ...}
```

Examples (as the model would call them; all values below are illustrative, not real data):

```text
garmin_daily_range(metric="sleep_score", start="2026-01-05", end="2026-01-11")
-> {"metric":"sleep_score","calls":1,"rows":7,"data":[{"date":"2026-01-05","value":81}, ...]}

garmin_activity_timeseries(activity_id="12345678901", metrics="directHeartRate,directPower", points=100)
-> {"totalPoints":1500,"returnedPoints":100,"columns":["directTimestamp","sumDuration","directHeartRate","directPower"],
    "units":{"directHeartRate":"bpm","directPower":"watt"},"series":{"directHeartRate":[142,148,...],...}}

garmin_sleep_detail(date="2026-01-10", include="hrv,skin_temp,breathing")
-> {"summary":{"sleepTimeSeconds":27000,"sleepNeed":{"actual":480,"feedback":"NONE",...},"sleepScores":{...}},
    "hrv":{"hrvData":{"count":90,"returned":30,"values":[[1767999600000,55.0],...]},"avgOvernightHrv":57.0,"hrvStatus":"BALANCED"},
    "skin_temp":{"avgSkinTempDeviationC":-0.2},"breathing":{"breathingDisruptionData":{...}}}

garmin_raw_get(path="/wellness-service/stats/daily/sleep/score/2026-01-05/2026-01-11", jq_path="[*].value")
-> [81,77,84,79,88,75,83]
```

Everything else is auto-generated. A few of the 178 extras: `get_sleep_daily`, `get_sleep_stats_weekly`,
`get_hrv_data_range`, `get_daily_body_battery_stats`, `get_training_four_week_load_balance`,
`get_training_readiness_range`, `get_heart_rate_zones_v2`, `get_power_zones`, `get_sensors`, `get_ecg_list`,
`get_glucose_data`, `get_health_snapshots`, `get_jetlag_status`, `get_personal_record_candidates`,
`get_fastest_splits`, `get_activity_laps`, `get_activity_power_curve`, `get_gear_list`, `get_calendar_week`,
`get_upcoming_events`, `get_golf_summary`, `get_menstrual_cycle_summary`, `search_activities`, ...

## Profiles and environment

| Variable | Default | Effect |
|---|---|---|
| `GARMIN_EVERYTHING_PROFILE` | `compact` | `compact`: 8 hand-written tools + the `garmin_call` router. `extras`: flat read tools garmin_mcp lacks. `all`: every flat read tool. `full`: read + write. CLI: `--profile`. |
| `GARMIN_EVERYTHING_WRITES` | unset | Must be `1` for `full` to register write tools, and for `compact` to let `garmin_call` reach write methods. |
| `GARMIN_EVERYTHING_GROUPS` | all | Comma list of groups to keep: `sleep,hrv,stress,body_battery,heart_rate,steps,floors,respiration,spo2,hydration,weight,nutrition,blood_pressure,glucose,ecg,health_snapshot,training,metrics,activities,workouts,courses,gear,devices,badges,challenges,calendar,goals,jetlag,menstrual,golf,profile,reports,other`. |
| `GARMIN_ENABLED_TOOLS` | unset | Comma allowlist of auto-generated tool names (case-insensitive), same semantics as garmin_mcp. |
| `GARMIN_DISABLED_TOOLS` | unset | Comma denylist; ignored when the allowlist is set. |
| `GARMIN_EVERYTHING_MAX_BYTES` | `60000` | Size budget per result; larger payloads are summarised. `0` disables. |
| `GARMIN_EVERYTHING_REDACT` | `1` | Recursive redaction of personal keys. Set `0` to disable. |
| `GARMIN_EVERYTHING_COMPACT` | `1` | Response compaction (drop nulls/empties/noise keys, round floats). Set `0` to disable. |
| `GARMIN_EVERYTHING_CACHE_TTL` | `300` | Seconds a read result stays in the in-memory cache (512 entries, LRU). `0` disables. |
| `GARMIN_EVERYTHING_CALL_TIMEOUT` | `90` | Seconds before a stalled Garmin request is abandoned. `0` disables. |
| `GARMIN_EVERYTHING_EXPORT_DIR` | `~/.cache/garmin-everything-mcp/export` | Default directory for `garmin_export`. |
| `GARMIN_EVERYTHING_DOWNLOAD_DIR` | `~/.cache/garmin-everything-mcp/downloads` | Where the `download_*` tools save files. |
| `GARMIN_EVERYTHING_TRANSPORT` / `HOST` / `PORT` | `stdio` / `127.0.0.1` / `8001` | Also `--transport streamable-http --port 8001` on the CLI. |
| `GARMINTOKENS` | `~/.garminconnect` | Token directory, identical to garmin_mcp. |
| `GARMINTOKENS_BASE64` | `~/.garminconnect_base64` | Base64 token file fallback, identical to garmin_mcp. |
| `GARMIN_IS_CN` | `false` | Use garmin.cn. |

The hand-written `garmin_*` tools are always registered; the router tools only in `compact`.

## Size budget, compaction and redaction

Every tool returns a JSON string. If it exceeds `GARMIN_EVERYTHING_MAX_BYTES`, you get a structural summary
(keys, list lengths, first items) with `"truncated": true`, the original size, and a hint pointing at
`garmin_raw_get(fields=, jq_path=)` or the downsampling tools. Errors come back as
`{"error": ..., "type": ..., "hint": ...}` with actionable hints (expired tokens, rate limit, 404 for a feature your
device lacks, bad date format). The server never crashes on a tool call.

Before the budget is checked, results are **compacted** (silently, no marker is added; `GARMIN_EVERYTHING_COMPACT=0`
turns it off):

- keys whose value is `null`, `""`, `[]` or `{}` are dropped recursively (a dict that becomes empty is dropped
  too); list *items* are never removed, so `[timestamp, null]` series pairs keep their alignment;
- known noise keys are dropped: `userRoles`, `userProfilePK`/`userProfilePk`, `userId`, `ownerId`,
  `ownerProfileImageUrl*`, `profileImageUrl*`, `activityUUID`, `summarizedDiveInfo`, `privacy`, `manufacturer`
  (`deviceId` and all other ids are kept);
- keys ending in `UUID` are dropped, except for UUID-related calls (health snapshots, gear, any method with a
  `uuid` parameter, raw paths mentioning them) where the UUID is needed as a later parameter;
- floats are rounded to 3 decimals; integral floats >= 1e9 (epoch seconds or milliseconds) become ints. Ints and
  strings are untouched.

Metadata tools (`garmin_methods`, `garmin_describe`, `garmin_coverage`, `garmin_endpoint_catalog`) are not compacted.

Redaction masks, recursively and case-insensitively, any key matching `email`, `userName`, `firstName`,
`lastName`, `fullName`, `displayName`, `birthDate`, `address`, `phone` (including prefixed variants such as
`ownerFullName`) with `"[redacted]"`. The display name is still used internally for URL paths. Numeric ids
(profile, device, activity) are not redacted because tools need them as parameters.

## Cache and concurrency

Read calls (every library method plus `garmin_raw_get`'s `connectapi`) are cached in memory for
`GARMIN_EVERYTHING_CACHE_TTL` seconds (default 300, 0 disables), keyed on method and arguments, at most 512 entries.
`fresh=true` on `garmin_call` and on the range/series tools bypasses and refreshes the entry. Any write call clears
the whole cache. `garmin_coverage` reports hits, misses and entry count. `download_*` tools are never cached.

`garmin_daily_range` fetches its 28-day chunks and `garmin_export` its days four at a time (order preserved;
garminconnect's client pools connections and serialises token refresh). Export keeps a 0.3 s pause per worker between
that worker's own requests.

## Raw endpoint escape hatch

`garmin_endpoint_catalog(search="metrics-service")` lists what is known; `garmin_raw_get` calls it. The catalog
bundles two sources: paths **verified** on 2026-11-17 against a real account (shapes noted), and every
`*-service/` path template the installed library touches, extracted by walking its AST
(`scripts/gen_endpoints.py`). Fifteen library methods returned 404/400 for the probing account (naps, lifetime
totals, acclimation, running economy, power curve, one-rep max, ECG, health snapshots, ...) and are flagged; they
may work for you if your device records that data.

## Write safety

Methods are classified by name prefix: `add_ create_ delete_ update_ set_ upload_ schedule_ unschedule_ push_ send_
import_ reschedule_ move_ confirm_ init_ request_ copy_ convert_ remove_` are WRITE, everything else is READ.
Flat write tools only exist when `GARMIN_EVERYTHING_PROFILE=full` **and** `GARMIN_EVERYTHING_WRITES=1`, are
described with a `[WRITE: modifies your Garmin account]` prefix, and carry `readOnlyHint=false, destructiveHint=true`.
In `compact`, `garmin_call` refuses write methods (and `garmin_methods` hides them) unless `GARMIN_EVERYTHING_WRITES=1`.
Read tools are not tagged in their text; their `readOnlyHint=true` annotation says so.
`login`, `logout`, `resume_login`, `request_reload`, the raw `connectapi`/`download` helpers and the GraphQL
escape hatch are never auto-generated. Methods that return bytes (`download_*`) are wrapped by small overrides that
save the file locally and return its path.

## Privacy

This repository contains no personal data: the bundled endpoint lists only hold path templates with `{dn}`
placeholders, tests use a fake Garmin class, and the smoke tests are run locally. Tokens live where garmin_mcp
puts them and are never copied. `garmin_export` writes to your machine only, with redaction applied, and the
`.gitignore` refuses token files and exports by default.

## Updating when python-garminconnect releases

```bash
uv lock --upgrade-package garminconnect
uv run python scripts/gen_endpoints.py     # refresh the endpoint catalog from the new source
uv run python scripts/gen_coverage.py      # refresh docs/COVERAGE.md and the badge line
uv run python scripts/measure_context.py   # re-measure tools / schema KB / tokens per profile for the table above
uv run pytest                              # the committed coverage file is checked against the live registry
```

New methods appear as tools automatically. If one needs special handling (odd signature, bytes return), add it to
`OVERRIDES` or `SKIP` in `src/garmin_everything_mcp/registry.py`.

## Development

```bash
git clone https://github.com/dlekdns08/garmin-everything-mcp && cd garmin-everything-mcp
uv sync
uv run pytest                               # 74 tests, no network
uv run garmin-everything-mcp --profile all  # stdio (default profile is compact)
npx @modelcontextprotocol/inspector uv run garmin-everything-mcp
```

Layout: `registry.py` (introspection, classification, profiles, overrides, router helpers), `router.py`
(`garmin_methods` / `garmin_describe` / `garmin_call`), `results.py` (JSON, redaction, compaction, size budget, error
hints), `cache.py` (TTL + LRU cache), `pathsel.py` (jq-like resolver), `client.py` (lazy token login with a lock,
cached calls), `tools_extra.py` (the eight hand-written tools), `server.py` (FastMCP wiring and CLI),
`data/` (garmin_mcp method and tool name lists, verified and generated endpoint catalogs),
`scripts/measure_context.py` (context-cost measurement per profile).

## How the garmin_mcp list was derived

`data/garmin_mcp_wrapped_methods.txt` is the set of `garmin_client.<method>(` calls grepped from garmin_mcp's
`src/garmin_mcp/*.py` (105 names, 99 of which are `Garmin` methods in 0.3.20; the rest are HTTP helpers such as
`post`/`put`). `data/garmin_mcp_tool_names.txt` is every `@app.tool`-decorated function name in the same tree
(153 names), because a few garmin_mcp tools shadow library method names without calling them
(`get_heart_rate_zones`, `get_courses`, `get_calendar_events`, the `get_nutrition_daily_*` trio, ...). The
`extras` profile excludes the union of both lists.

## Credits

- [Taxuspt/garmin_mcp](https://github.com/Taxuspt/garmin_mcp) for the server this one is designed to sit next to,
  and for the token conventions it established.
- [cyberjunky/python-garminconnect](https://github.com/cyberjunky/python-garminconnect) for the library that does
  all the real work. Every tool here is one of its methods.

MIT licensed. Not affiliated with Garmin.
