# API reference

Generated from the code by `tools/build_reference.py`. A test fails if it is out of date.

## TransitClient

Asks one provider for public transport data.

    async with TransitClient() as client:
        departures = await client.departures("Bochum Hbf")

`"vrr"`, the default, asks the live service. `"demo"` is an invented town that works
offline. Pass a `Provider` instance to use your own.

### aclose

```text
aclose()
    -> None
```



### search_stations

```text
search_stations(query: str, *, limit: int = 10)
    -> list[Stop]
```

Find stops by name, best match first. Returns an empty list if none match.

### nearby

```text
nearby(lat: float, lon: float, *, radius_m: int = 500, limit: int = 10)
    -> list[Stop]
```

Find stops around a coordinate, nearest first.

### departures

```text
departures(stop: StopLike, *, when: datetime | None = None, limit: int = 20)
    -> list[StopEvent]
```

Next departures from a stop. VRR returns at most 40.

### arrivals

```text
arrivals(stop: StopLike, *, when: datetime | None = None, limit: int = 20)
    -> list[StopEvent]
```

Next arrivals at a stop. VRR returns at most 40.

### journeys

```text
journeys(
    origin: StopLike | GeoPoint,
    destination: StopLike | GeoPoint,
    *,
    when: datetime | None = None,
    arrive_by: bool = False,
    limit: int = 3,
    deutschlandticket_only: bool = False,
)
    -> list[Journey]
```

Plan journeys. `when` is the departure time, or arrival with `arrive_by`.

`deutschlandticket_only` avoids long-distance trains and drops every journey
that is not clearly covered, including those with an unknown verdict.
Fewer than `limit` journeys may be returned. VRR gives at most nine.

### disruptions

```text
disruptions(stop: StopLike)
    -> list[Disruption]
```

Current messages for a stop, such as closures, works or broken lifts.

## Errors

Every error derives from `TransitError`, so one `except` catches them all.

| Error | Meaning |
| --- | --- |
| `AmbiguousStopError` | A stop name has no clear match. `candidates` holds the options, best first. |
| `ConfigurationError` | The library is not configured correctly, or the client is already closed. |
| `InvalidArgumentError` | The question itself makes no sense, e.g. a time without a time zone. |
| `InvalidResponseError` | The provider answered, but not in the format we understand. |
| `ProviderUnavailableError` | The provider could not be reached or kept failing after all retries. |
| `RateLimitedError` | The provider asked us to slow down for longer than we are willing to wait. |
| `StopNotFoundError` | No stop matches the given name or ID. |
| `TransitError` | Base class for every error raised by this library. |
| `UnsupportedCapabilityError` | The chosen provider cannot answer this kind of request. |

## Data models

All models are immutable Pydantic models. Times are in UTC; `to_berlin()` converts them.

### Disruption

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | `str` | |
| `title` | `str` | |
| `text` | `str` | |
| `kind` | `str \| None` | |
| `priority` | `str \| None` | |
| `periods` | `tuple[DisruptionPeriod, ...]` | |
| `url` | `str \| None` | |
| `provenance` | `Provenance` | |

### EventTime

One arrival or departure time, keeping timetable and live data apart.

| Field | Type | Meaning |
| --- | --- | --- |
| `planned` | `UtcDatetime` | |
| `predicted` | `UtcDatetime \| None` | Live estimate. `None` means there is no live data. |
| `actual` | `UtcDatetime \| None` | Confirmed time. No provider supplies it yet. |
| `cancelled` | `bool` | |
| `status` | `TimeStatus` | |
| `expected` | `datetime` | Best available time: actual, else predicted, else planned. |
| `delay` | `timedelta \| None` | Deviation from plan. `None` means unknown or cancelled, never "on time". |

### GeoPoint

| Field | Type | Meaning |
| --- | --- | --- |
| `lat` | `float` | |
| `lon` | `float` | |

### Journey

| Field | Type | Meaning |
| --- | --- | --- |
| `legs` | `tuple[Leg, ...]` | |
| `deutschlandticket` | `TicketVerdict` | |
| `provenance` | `Provenance` | |
| `transit_legs` | `tuple[Leg, ...]` | |
| `transfers` | `int` | |
| `departure` | `EventTime \| None` | |
| `arrival` | `EventTime \| None` | |
| `duration` | `timedelta \| None` | Expected door-to-door time, using live estimates where available. |
| `cancelled` | `bool` | |
| `has_missed_connection` | `bool` | True if live estimates say a leg arrives after the next one has left. |

### Leg

Part of a journey. `line` is `None` for walking.

| Field | Type | Meaning |
| --- | --- | --- |
| `line` | `Line \| None` | |
| `direction` | `str \| None` | |
| `origin` | `StopCall` | |
| `destination` | `StopCall` | |
| `intermediate_stops` | `tuple[StopCall, ...]` | |
| `distance_m` | `float \| None` | |
| `duration` | `timedelta` | |
| `disruptions` | `tuple[Disruption, ...]` | |
| `is_walk` | `bool` | |
| `cancelled` | `bool` | |

### Line

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `str` | |
| `mode` | `TransportMode` | |
| `category` | `str \| None` | Train category such as RE, S or ICE. Rail only. |
| `trip_number` | `str \| None` | |
| `operator` | `Operator \| None` | |

### Provenance

Where a record came from and when the provider was asked.

| Field | Type | Meaning |
| --- | --- | --- |
| `provider` | `str` | |
| `observed_at` | `UtcDatetime` | When the provider answered. A cached record keeps the original time. |
| `attribution` | `str` | Show this text next to the data. |
| `source_url` | `str` | |
| `terms_url` | `str` | |

### Stop

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | `str` | |
| `name` | `str` | |
| `provider` | `str` | Which provider the ID belongs to. IDs of different providers do not mix. |
| `location` | `GeoPoint \| None` | |
| `modes` | `frozenset[TransportMode]` | |
| `match_quality` | `int \| None` | Provider-specific search score. Only comparable within one search. |
| `distance_m` | `float \| None` | Distance from the search point, set by nearby searches. |

### StopCall

A vehicle calling at a stop. A missing arrival or departure stays `None`.

| Field | Type | Meaning |
| --- | --- | --- |
| `stop` | `Stop` | |
| `arrival` | `EventTime \| None` | |
| `departure` | `EventTime \| None` | |
| `planned_platform` | `str \| None` | |
| `platform` | `str \| None` | |

### StopEvent

One row of a departure or arrival board.

| Field | Type | Meaning |
| --- | --- | --- |
| `kind` | `StopEventKind` | |
| `stop` | `Stop` | |
| `line` | `Line` | |
| `direction` | `str \| None` | Destination for departures, origin for arrivals. |
| `time` | `EventTime` | |
| `planned_platform` | `str \| None` | |
| `platform` | `str \| None` | |
| `disruptions` | `tuple[Disruption, ...]` | |
| `provenance` | `Provenance` | |

### TicketVerdict

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | `TicketStatus` | |
| `reason` | `str` | |

## Fixed values

**Capability:** `stop_search`, `nearby`, `stop_events`, `journeys`, `disruptions`

**StopEventKind:** `departure`, `arrival`

**TicketStatus:** `eligible`, `not_eligible`, `unknown`

**TimeStatus:** `scheduled`, `predicted`, `actual`, `cancelled`

**TransportMode:** `long_distance_rail`, `regional_rail`, `suburban_rail`, `subway`, `tram`, `bus`, `community_bus`, `rail_replacement`, `on_demand`, `cable`, `ferry`, `flight`, `other`

## Settings

Environment variables, or arguments of `Settings(...)`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `TRANSITCORE_PROVIDER` | `'vrr'` | Used when no provider is named in code: `vrr` or `demo`. |
| `TRANSITCORE_CONTACT` | `''` | URL or e-mail address sent to providers in the User-Agent header. |
| `TRANSITCORE_TIMEOUT_SECONDS` | `20.0` | Longest wait for one HTTP response. |
| `TRANSITCORE_MAX_ATTEMPTS` | `3` | Tries per request, for connection problems, 429 and 5xx. |
| `TRANSITCORE_MAX_SECONDS` | `60.0` | Longest wait in total, including the rate limiter and all retries. |
| `TRANSITCORE_RATE_PER_SECOND` | `2.0` | Average number of requests sent to a provider. |
| `TRANSITCORE_RATE_BURST` | `5` | Requests that may be sent at once before the average applies. |
| `TRANSITCORE_CACHE_ENTRIES` | `512` | Answers kept in memory. 0 switches the cache off. |
| `TRANSITCORE_VRR_BASE_URL` | `'https://openservice.vrr.de/openservice/'` | |
