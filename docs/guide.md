# Guide

All examples use the invented town of the `demo` provider. Replace `"demo"` with `"vrr"` for real data.

## Name a stop

A stop can be a search result, an ID or a name.

```python
import asyncio

from transitcore import AmbiguousStopError, TransitClient


async def main() -> None:
    async with TransitClient("demo") as client:
        try:
            await client.departures("st")
        except AmbiguousStopError as error:
            print("Which one?", [stop.name for stop in error.candidates])


asyncio.run(main())
```

Travelling to the wrong place is worse than an extra question, so a vague name is an error. In an application, let the user pick from `search_stations()` and keep the ID.

## Show times honestly

```python
import asyncio
from datetime import UTC, datetime

from transitcore import TimeStatus, TransitClient


async def main() -> None:
    when = datetime(2027, 1, 9, 9, 0, tzinfo=UTC)
    async with TransitClient("demo") as client:
        for item in await client.departures("Markt", when=when, limit=20):
            match item.time.status:
                case TimeStatus.CANCELLED:
                    text = "cancelled"
                case TimeStatus.SCHEDULED:
                    text = "timetable only, no live data"
                case _:
                    text = f"expected {item.time.expected:%H:%M} UTC"
            print(item.line.name, item.direction, text)


asyncio.run(main())
```

- `delay` is `None` if it is unknown or the trip is cancelled. It is never 0 by default.
- Every time is in UTC. Convert it with `to_berlin()` when you show it.
- A time without a zone is rejected.

## Handle errors

```python
import asyncio

from transitcore import (
    InvalidResponseError,
    ProviderUnavailableError,
    RateLimitedError,
    StopNotFoundError,
    TransitClient,
    TransitError,
)


async def show(name: str) -> None:
    try:
        async with TransitClient("demo") as client:
            print(await client.departures(name, limit=1))
    except StopNotFoundError:
        print("There is no such stop.")
    except (ProviderUnavailableError, RateLimitedError):
        print("The service does not answer. Try again later.")
    except InvalidResponseError:
        print("The service sent something unexpected. We cannot say what runs.")
    except TransitError as error:  # everything else this library raises
        print(f"Error: {error}")


asyncio.run(show("Atlantis"))
```

An empty list means that the provider really has nothing. A failure always raises.

## Deutschlandticket

```python
import asyncio
from datetime import UTC, datetime

from transitcore import TransitClient


async def main() -> None:
    when = datetime(2027, 1, 9, 10, 0, tzinfo=UTC)
    async with TransitClient("demo") as client:
        for journey in await client.journeys("Musterstadt Hbf", "Seehafen", when=when):
            print(journey.deutschlandticket.status, "-", journey.deutschlandticket.reason)
        covered = await client.journeys(
            "Musterstadt Hbf", "Seehafen", when=when, deutschlandticket_only=True
        )
        assert all(journey.deutschlandticket.status == "eligible" for journey in covered)


asyncio.run(main())
```

With `deutschlandticket_only`, journeys with an `unknown` verdict are left out too. The rules and their sources are in [tickets.md](tickets.md).

## Test your own application

Use the `demo` provider, or write a `Provider` that returns exactly what a test needs:

```python
import asyncio

from transitcore import Capability, Provider, Stop, TransitClient


class OneStop(Provider):
    name = "mine"
    capabilities = frozenset({Capability.STOP_SEARCH})

    async def search_stops(self, query: str, *, limit: int) -> list[Stop]:
        return [Stop(id="1", name=query, provider=self.name)]


async def main() -> None:
    async with TransitClient(OneStop()) as client:
        assert (await client.search_stations("Home"))[0].name == "Home"


asyncio.run(main())
```

## Logging

The library logs to the `transitcore` logger. Retries and skipped records are logged with the request address, which contains stop IDs or coordinates. If you run a service, treat these logs as personal data.
