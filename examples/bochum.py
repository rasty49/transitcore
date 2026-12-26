"""Live example: python examples/bochum.py"""

import asyncio

from transitcore import TransitClient
from transitcore.timeutil import to_berlin


async def main() -> None:
    async with TransitClient(provider="vrr") as client:
        stations = await client.search_stations("Bochum Hbf")
        print(f"Station: {stations[0].name} ({stations[0].id})\n")

        print("Departures")
        for item in await client.departures(stations[0], limit=8):
            delay = item.time.delay
            live = "no live data" if delay is None else f"{delay.total_seconds() / 60:+.0f} min"
            planned = to_berlin(item.time.planned)
            print(f"  {planned:%H:%M}  {item.line.name:<8} {item.direction:<32} {live}")

        print("\nBochum Hbf to Dortmund Hbf")
        for journey in await client.journeys(origin="Bochum Hbf", destination="Dortmund Hbf"):
            assert journey.departure
            assert journey.arrival
            lines = " > ".join(leg.line.name for leg in journey.legs if leg.line)
            print(
                f"  {to_berlin(journey.departure.expected):%H:%M}-"
                f"{to_berlin(journey.arrival.expected):%H:%M}  {lines:<12} "
                f"Deutschlandticket: {journey.deutschlandticket.status}"
            )


asyncio.run(main())
