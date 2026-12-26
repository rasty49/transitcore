# TransitCore

Typed, async Python access to German public transport data. It turns raw provider responses into one clean data model and is honest about what it does not know.

```python
import asyncio
from transitcore import TransitClient


async def main():
    async with TransitClient(provider="vrr") as client:
        stations = await client.search_stations("Bochum Hbf")
        departures = await client.departures(stations[0])
        journeys = await client.journeys(origin="Bochum Hbf", destination="Dortmund Hbf")


asyncio.run(main())
```

*Removed before publication: sample output with live VRR data.*

## Why not just call the API?

The provider's responses contain traps, all found by testing against the live service:

| What the provider does | What TransitCore does |
|---|---|
| Copies the timetable into the "estimated" field for untracked trips | Reports `delay = None` (unknown), not "on time" |
| Returns unrelated stops for an unknown stop ID | Raises `StopNotFoundError` |
| Sends errors with HTTP 200 | Raises a specific exception |
| Offers a journey that has already left, and at most three in total | Drops it and asks again until your limit is met |
| Says nothing about the Deutschlandticket | Applies dated rules and answers `eligible`, `not_eligible` or `unknown` |

## Install

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python examples/bochum.py
```

## Use

**Command line**

```bash
uv run transitcore departures "Bochum Hbf"
uv run transitcore journeys "Bochum Hbf" "Köln Hbf" --when 2026-12-28T09:00 --dticket
uv run transitcore --json disruptions "Bochum Hbf"
```

**REST API**, with interactive docs at `http://localhost:8000/docs`

```bash
uv run uvicorn transitcore.api:app
# or
docker build -t transitcore . && docker run -p 8000:8000 transitcore
```

**Python**

| Method | Returns |
|---|---|
| `search_stations(query)` | Stops, best match first |
| `nearby(lat, lon)` | Stops, nearest first |
| `departures(stop)`, `arrivals(stop)` | Board entries with plan and prediction kept apart |
| `journeys(origin, destination, when=, arrive_by=, deutschlandticket_only=)` | Journeys with legs and intermediate stops |
| `disruptions(stop)` | Current messages |

A stop can be a search result, an ID, or a clear name. A vague name raises `AmbiguousStopError` with suggestions. All errors derive from `TransitError`.

Settings are environment variables, listed in [.env.example](.env.example). Copy it to `.env` and load it with `uv run --env-file .env ...`; the library does not read the file by itself.

## Test

```bash
uv run pytest            # synthetic data, no network
uv run pytest -m live    # about ten real requests to VRR, run by hand
```

## Limitations

- **One provider so far.** Transitous is next. Reachability needs it, because VRR does not offer it.
- **Development access only.** The default VRR server is meant for research, testing and hobby use. A public service must register with VRR.
- **Cancellations are tested with synthetic data only.** None occurred during live tests, so the exact format is an assumption.
- **No confirmed times.** VRR sends estimates and never marks one as final, so `actual` is always empty.
- **Ticket verdicts are guidance.** Long-distance exceptions come from press reports and are therefore reported as `unknown`.
- **Clock change in autumn.** During the repeated hour VRR cannot tell the two times apart. Departures are corrected, journeys may start up to an hour early.

## Data and licences

The code is [MIT licensed](LICENSE). The data is not ours: see [docs/data_sources.md](docs/data_sources.md). Every record carries its source and the time it was fetched.

Design notes are in [docs/architecture.md](docs/architecture.md) and [docs/learning](docs/learning/README.md).
