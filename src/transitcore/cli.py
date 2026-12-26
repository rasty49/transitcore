"""Command line interface: ``transitcore departures "Bochum Hbf"``."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import datetime

from transitcore.client import TransitClient
from transitcore.errors import TransitError
from transitcore.models import Disruption, EventTime, Journey, Stop, StopEvent, TimeStatus
from transitcore.timeutil import BERLIN, to_berlin

Record = Stop | StopEvent | Journey | Disruption


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="transitcore", description=__doc__)
    parser.add_argument("--json", action="store_true", help="print full records as JSON")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search", help="find stops by name")
    search.add_argument("query")
    for name in ("departures", "arrivals"):
        board = commands.add_parser(name, help=f"show {name}")
        board.add_argument("stop")
        board.add_argument("--limit", type=int, default=10)
        board.add_argument("--when", type=_local_time, help="e.g. 2026-12-28T09:00, German time")
    disruptions = commands.add_parser("disruptions", help="show messages for a stop")
    disruptions.add_argument("stop")
    journeys = commands.add_parser("journeys", help="plan a journey")
    journeys.add_argument("origin")
    journeys.add_argument("destination")
    journeys.add_argument("--when", type=_local_time, help="departure, German time")
    journeys.add_argument("--dticket", action="store_true", help="Deutschlandticket only")
    return parser


def _local_time(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=BERLIN)


async def _query(client: TransitClient, args: argparse.Namespace) -> Sequence[Record]:
    match args.command:
        case "search":
            return await client.search_stations(args.query)
        case "departures":
            return await client.departures(args.stop, when=args.when, limit=args.limit)
        case "arrivals":
            return await client.arrivals(args.stop, when=args.when, limit=args.limit)
        case "disruptions":
            return await client.disruptions(args.stop)
        case _:
            return await client.journeys(
                args.origin,
                args.destination,
                when=args.when,
                deutschlandticket_only=args.dticket,
            )


def _time(time: EventTime | None) -> str:
    if time is None:
        return "--:--"
    text = f"{to_berlin(time.planned):%H:%M}"
    if time.status is TimeStatus.CANCELLED:
        return f"{text} cancelled"
    if time.delay is None:
        return f"{text} (timetable)"
    return f"{text} {time.delay.total_seconds() / 60:+.0f}"


def _line(record: Record) -> str:
    match record:
        case Stop():
            return f"{record.id:<20} {record.name}"
        case StopEvent():
            platform = f"  platform {record.platform}" if record.platform else ""
            return (
                f"{_time(record.time):<18} {record.line.name:<9} {record.direction or ''}{platform}"
            )
        case Disruption():
            return f"- {record.title}\n  {record.text}"
        case Journey():
            lines = " > ".join(leg.line.name if leg.line else "walk" for leg in record.legs)
            return (
                f"{_time(record.departure)} -> {_time(record.arrival)}  {lines}  "
                f"[Deutschlandticket: {record.deutschlandticket.status}]"
            )


async def _run(args: argparse.Namespace, client: TransitClient | None) -> int:
    async with client or TransitClient() as active:
        try:
            records = await _query(active, args)
        except (TransitError, ValueError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
    if args.json:
        dumped = [record.model_dump(mode="json") for record in records]
        print(json.dumps(dumped, ensure_ascii=False, indent=2))
    elif not records:
        print("Nothing found.")
    else:
        for record in records:
            print(_line(record))
    return 0


def main(argv: Sequence[str] | None = None, client: TransitClient | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles may default to cp1252.
    return asyncio.run(_run(_parser().parse_args(argv), client))


if __name__ == "__main__":
    sys.exit(main())
