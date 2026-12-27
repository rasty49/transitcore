# TransitCore

**Public transport data for Python that tells you what it does not know.**

German transport APIs answer in a way that is easy to misread. This train has no live data, but the response does not say so. It copies the timetable into the "estimated" field (shortened, invented values):

```json
{"departureTimePlanned": "10:00", "departureTimeEstimated": "10:00", "isRealtimeControlled": false}
```

A simple client shows "on time". TransitCore shows that nobody knows:

```text
planned 10:00   predicted None   delay None   status scheduled
```

It is a typed, async library with one data model for stops, departures, journeys and disruptions, currently for the VRR network (Ruhr area and Düsseldorf). It also judges whether the Deutschlandticket covers a journey, and answers "unknown" when that is unclear.

## Try it in a minute, without a network

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. In a copy of this repository:

```bash
uv sync
uv run transitcore journeys Waldrand Seehafen --provider demo --when 2027-01-09T10:00
```

```text
10:00 (timetable) -> 10:52 +0  T4 > RE1  [Deutschlandticket: eligible]
10:10 +0 -> 10:52 +0  T4 > RE1  [Deutschlandticket: eligible]
10:20 +0 -> 11:14 +3  T4 > ICE 900  [Deutschlandticket: not_eligible]

Invented demo data. No such trains exist.
```

`demo` is a small invented town. It has late, cancelled and untracked trips, so you can build and test an application without calling a real service.

For real data, leave out `--provider demo`:

```bash
uv run transitcore departures "Bochum Hbf"
```

## Use it in Python

In your own project:

```bash
uv add git+https://github.com/rasty49/transitcore --tag v0.1.0
```

```python
import asyncio

from transitcore import TransitClient, to_berlin


async def main() -> None:
    async with TransitClient("demo") as client:  # "vrr" for real data
        for item in await client.departures("Markt", limit=5):
            delay = "no live data" if item.time.delay is None else item.time.delay
            print(
                f"{to_berlin(item.time.planned):%H:%M} {item.line.name} {item.direction}: {delay}"
            )


asyncio.run(main())
```

There is also a REST API (`uv sync --extra api`, then `uv run uvicorn transitcore.api:app`). It has no login and no per-user limit, so use it on your own machine or behind something that does.

## What it handles for you

| VRR does this | TransitCore does this |
|---|---|
| Copies the timetable into the estimate of untracked trips | `delay` is `None`, not zero |
| Keeps a footpath at its planned time after a late train | Moves the walk, then checks whether the connection still works |
| Reports errors with HTTP 200 | Raises an exception and never caches the error |
| Answers an unknown stop ID with unrelated stops | Raises `StopNotFoundError` |
| Returns three journeys at most, some already gone | Asks again until your limit is met, nine at most |
| Says nothing about the Deutschlandticket | `eligible`, `not_eligible` or `unknown`, with a reason |

All of these were observed on the live service. The library also limits its request rate, retries temporary failures and keeps answers for a short time.

## Documentation

- [Guide](docs/guide.md): errors, missing data, tickets, your own tests
- [Tickets](docs/tickets.md): each Deutschlandticket rule with its source
- [API reference](docs/reference.md): generated from the code
- [Providers](docs/providers.md): what each one can do, and the terms of the data
- [Architecture](docs/architecture.md): structure and the reasons behind it
- [Changelog](CHANGELOG.md)

## Limitations

- **One real provider.** Only VRR is implemented. Long-distance and nationwide journeys are only as good as VRR's answer.
- **Not for public services yet.** VRR's open server is for research, testing and hobby use. Anything else needs an agreement with VRR.
- **Cancellations are unverified for VRR.** None occurred in our live tests, so the [format is an assumption](docs/providers.md#cancellations-an-unverified-assumption). A cancelled trip could look normal.
- **Ticket verdicts are guidance.** They follow the [official tariff of 8 December 2026](docs/tickets.md). Where it is unclear, the answer is `unknown`.
- **The repeated hour in autumn.** VRR cannot tell the two passes apart. A departure board for the second one is corrected or refused. Journeys can start up to an hour early.

## Development

```bash
uv run pytest           # offline, invented data
uv run pytest -m live   # about ten real requests to VRR, run by hand
uv run ruff check . && uv run mypy
```

Every code example in this documentation is run by the tests.

Code: [MIT licence](LICENSE). The transport data belongs to its providers, see [Providers](docs/providers.md). This project is not affiliated with VRR.
