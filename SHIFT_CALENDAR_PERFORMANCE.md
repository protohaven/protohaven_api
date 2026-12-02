# Shift schedule load performance: /techs#cal

Date: 2026-12-02
Scope: loading the editable shift forecast shown on the Techs Dashboard Cal tab.

## Load path

1. `/techs` serves the Svelte app (`protohaven_api/handlers/techs.py:techs_dash`).
2. The Cal tab is the default active tab (`svelte/src/routes/techs/+page.svelte`).
3. `Shifts` becomes visible immediately and calls `refresh()`
   (`svelte/src/lib/techs/shifts.svelte`).
4. `refresh()` issues:

   ```
   GET /techs/forecast?date=YYYY-MM-DD&days=N
   ```

5. `techs_forecast()` (`protohaven_api/handlers/techs.py`) calls
   `tauto.generate(date, days, include_pii=...)`.
6. `generate()` (`protohaven_api/automation/techs/techs.py`) does:
   - `airtable.get_forecast_overrides()`: fetch **all** override records
   - `neon.search_members_with_role(Role.SHOP_TECH, ...)`: fetch **all** shop
     techs via Neon's paginated search
   - `create_calendar_view()`: build `days` worth of AM/PM shifts, resolving
     override names to Neon members as needed.

The first load is therefore dominated by two large remote reads, plus one
remote read per override name in some cases.

## Bottlenecks

### B1: No server-side caching; every tab open and date-range change hits Neon and Airtable

`/techs/forecast` is not cached. `generate()` always re-fetches all shop techs
and all forecast overrides, even if the same calendar was generated a second
ago. This is the highest-impact issue: it multiplies slow upstream calls by
every user and every refresh.

Evidence:

- `techs_forecast()` calls `tauto.generate()` unconditionally.
- `generate()` calls `airtable.get_forecast_overrides()` and
  `neon.search_members_with_role()` unconditionally.
- The frontend refresh path re-fetches on each date change, and no
  `Cache-Control` headers are set on the response.

### B2: Neon search is paginated 50 records at a time

`neon_base.paginated_search()` hard-codes `"pageSize": 50`. A shop-tech role
search that returns a few hundred records requires multiple sequential Neon
round trips. Each Neon call also retries up to `connector/num_attempts` times
with a 20s timeout, so a slow page can stall the whole calendar.

Evidence:

- `protohaven_api/integrations/neon_base.py:paginated_search`
- `protohaven_api/integrations/data/connector.py:neon_request`

### B3: /techs/forecast requests heavy Neon fields it never returns

`generate(..., include_pii=True)` adds `Email 1`, `Clearances`, `Interest`,
and `Expertise` to the Neon output fields. The `/techs/forecast` handler
converts members to names and returns only `people` and `ovr.orig` names; it
does not return email, clearances, interests, or expertise. `Clearances` in
particular can be a large pipe-delimited field.

Evidence:

- `protohaven_api/automation/techs/techs.py:generate`
- `protohaven_api/handlers/techs.py:techs_forecast`

### B4: Airtable override fetch is unbounded and unprojected

`get_forecast_overrides()` fetches the entire `shop_tech_forecast_overrides`
table with no date filter and no field projection. As historical overrides
accumulate, every calendar load downloads and scans all of them even though a
default calendar only needs about three weeks and the frontend caps ranges at
60 days. The same pattern exists for `get_forecast_override()` on every save.

Evidence:

- `protohaven_api/integrations/airtable.py:get_forecast_overrides`
- `protohaven_api/integrations/airtable.py:get_forecast_override`

### B5: Override name resolution can issue one HTTP request per name

`resolve_overrides()` resolves override entries through
`_resolve_name_to_member()`, which calls `neon.cached_find_best_match()`.
When `cache_server/enabled` is true, that is an HTTP GET to the cache server
per name. A calendar with many overridden shifts therefore makes many small
sequential round trips, despite already having fetched every current shop tech
in the same request.

Evidence:

- `protohaven_api/automation/techs/techs.py:_resolve_name_to_member`
- `protohaven_api/automation/techs/techs.py:resolve_overrides`
- `protohaven_api/integrations/neon.py:cached_find_best_match`

### B6: Airtable and Neon fetches run sequentially

`generate()` fetches all overrides first, then all shop techs. The two calls
are independent, but they are sequential. During the first load the user pays
`airtable_latency + neon_latency` instead of `max(airtable_latency,
neon_latency)`.

Evidence:

- `protohaven_api/automation/techs/techs.py:generate`

### B7: Server does not enforce the frontend's day-range limit

The frontend caps calendar ranges at 60 days and defaults to about 17 days,
but `/techs/forecast` accepts any positive `days` value. A request such as
`days=100000` makes `create_calendar_view()` allocate and loop over 100,000
days.

Evidence:

- `svelte/src/lib/techs/calendar_range.ts`
- `protohaven_api/handlers/techs.py:techs_forecast`

## Recommendations

### R1: Add a short TTL cache for the forecast endpoint (highest impact)

Cache the final `/techs/forecast` response for 30-60 seconds, keyed by
`(date, days, include_pii)`. Invalidate it in `techs_forecast_override()`
after successful POST/DELETE.

Options:

- In-process TTL cache (simplest; acceptable for a single-process dev, but
  can be stale across multiple gunicorn workers).
- Cache in the existing cache server (better for multi-worker production).
- Set `Cache-Control: private, max-age=60` on the GET response as an
  additional cheap browser-side win.

Even 30 seconds is enough to collapse bursts of tab opens and date changes.

### R2: Trim Neon fields for the calendar endpoint

Separate "full name fields" from "contact/CRM fields" in `generate()`.

For `/techs/forecast`, include only the fields the calendar actually uses:

- `First Name`, `Last Name`, `Preferred Name`, `Pronouns`
- `Shop Tech Shift`, `Shop Tech First Day`, `Shop Tech Last Day`
- `Area Lead` only if another consumer of `generate()` needs it; the Cal tab
  does not.

Do not request `Email 1`, `Clearances`, `Interest`, or `Expertise` for this
endpoint. Keep the richer field set behind a separate parameter (for example
`include_contact_info=True`) for callers such as `commands/forwarding.py`
that do need email addresses.

### R3: Fetch only the override records in the requested date window

Give `get_forecast_overrides()` a start/end range and pass a DB filter:

- NocoDB: `where=(Shift Start,gte,...)~and(Shift Start,lte,...)`
- Airtable: `filterByFormula=IS_AFTER(...)` / `IS_BEFORE(...)`

Also request only the needed fields (`Shift Start`, `Override`,
`Last Modified`, and conditionally `Last Modified By`) to reduce payload.

Use the same range/exact-match filter in `get_forecast_override()` instead of
scanning the entire table.

### R4: Resolve override names against the already-fetched tech list

In `generate()`, build a normalized name-to-`Member` map from the shop tech
search results and pass it into `create_calendar_view()` /
`resolve_overrides()`. Use it before falling back to
`neon.cached_find_best_match()`.

Because `/techs/forecast` only displays names, the fallback for a name not in
the current shop tech list can usually be a name-only guest `Member`, not a
cache-server HTTP call. This removes per-name round trips for the common
case.

### R5: Fetch Airtable and Neon concurrently

Use a `ThreadPoolExecutor` (or similar) in `generate()` to fetch overrides and
shop techs concurrently. They are independent and read-only.

This is less important after R1, but it reduces the uncached first-load
latency from the sum to the max of the two upstream latencies.

### R6: Increase or tune Neon search page size

Change `paginated_search()` to use a larger page size (for example 100 or
200, if Neon supports it) and make the page size configurable. This reduces
the number of sequential pages for role searches.

### R7: Enforce a server-side `days` limit

Reject or clamp `days` above the same 60-day limit the frontend uses
(preferably use a shared constant or config value). This prevents accidental
or malicious large-range requests from allocating huge calendar views.

### R8: Frontend hygiene (secondary)

- Add an `AbortController` to `get('/techs/forecast', ...)` and cancel an
  in-flight refresh when the user changes the date range again.
- Debounce date-range changes slightly.
- Consider a stale-while-revalidate approach: render the previous calendar
  immediately and update it when the new fetch resolves.

These changes improve perceived performance under repeated interaction, but
they do not address the root upstream latency.

## Suggested order

1. R1 + R7: short TTL cache and server-side range cap. Small, high impact.
2. R2 + R3: reduce upstream payload for the common endpoint.
3. R4: eliminate per-name cache-server calls.
4. R5 + R6: reduce remaining latency and page-count overhead.
5. R8: frontend polish after backend latency is under control.
