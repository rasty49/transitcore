"""Hand-written EFA payloads.

SYNTHETIC: these imitate the structure of VRR responses but contain invented data.
VRR's terms do not allow redistributing real responses.
"""

from __future__ import annotations

from typing import Any

Json = dict[str, Any]

ALPHA = "de:05911:1"
BETA = "de:05911:2"


def location(stop_id: str = ALPHA, name: str = "Testhausen, Hbf", **extra: Any) -> Json:
    return {
        "id": stop_id,
        "name": name,
        "type": "stop",
        "coord": [51.5, 7.2],
        "parent": {"name": "Testhausen", "type": "locality"},
        **extra,
    }


def platform(stop_id: str = ALPHA, name: str = "Testhausen Hbf", track: str = "7") -> Json:
    return {
        "id": f"{stop_id}:0:{track}",
        "name": name,
        "type": "platform",
        "coord": [51.5, 7.2],
        "properties": {"platformName": track, "plannedPlatformName": track},
        "parent": location(stop_id, name),
    }


def transportation(
    name: str = "RE1", product_class: int = 13, train_type: str | None = "RE", **extra: Any
) -> Json:
    return {
        "disassembledName": name,
        "number": name,
        "product": {"class": product_class},
        "operator": {"id": "X", "name": "Testbahn"},
        "origin": {"name": "Startstadt"},
        "destination": {"name": "Zielstadt"},
        "properties": {"trainType": train_type, "trainNumber": "12345"},
        **extra,
    }


def event(
    planned: str = "2026-07-01T10:00:00Z",
    estimated: str | None = "2026-07-01T10:05:00Z",
    *,
    monitored: bool = True,
    prefix: str = "departure",
    **extra: Any,
) -> Json:
    record: Json = {
        "location": platform(),
        f"{prefix}TimePlanned": planned,
        "transportation": transportation(),
        **extra,
    }
    if estimated:
        record[f"{prefix}TimeEstimated"] = estimated
    if monitored:
        record |= {"isRealtimeControlled": True, "realtimeStatus": ["MONITORED"]}
    return record


def leg(
    departure: str = "2026-07-01T10:00:00Z",
    arrival: str = "2026-07-01T10:30:00Z",
    *,
    departure_live: str | None = None,
    arrival_live: str | None = None,
    monitored: bool = True,
    line: Json | None = None,
    **extra: Any,
) -> Json:
    record: Json = {
        "duration": 1800,
        "origin": {
            **platform(ALPHA, "Testhausen Hbf"),
            "departureTimePlanned": departure,
            "departureTimeEstimated": departure_live or departure,
        },
        "destination": {
            **platform(BETA, "Testhausen Süd"),
            "arrivalTimePlanned": arrival,
            "arrivalTimeEstimated": arrival_live or arrival,
        },
        "transportation": line or transportation(),
        **extra,
    }
    middle = {
        **platform("de:05911:3", "Testhausen Mitte"),
        "arrivalTimePlanned": departure,
        "departureTimePlanned": departure,
    }
    record.setdefault("stopSequence", [record["origin"], middle, record["destination"]])
    if monitored:
        record |= {"isRealtimeControlled": True, "realtimeStatus": ["MONITORED"]}
    return record


def walk(departure: str = "2026-07-01T10:30:00Z", arrival: str = "2026-07-01T10:40:00Z") -> Json:
    line = {"product": {"class": 100, "name": "footpath"}}
    return leg(departure, arrival, line=line, monitored=False, distance=603, stopSequence=[])


def disruption(**extra: Any) -> Json:
    return {
        "id": "msg-1",
        "type": "infrastructure",
        "priority": "normal",
        "timestamps": {"validity": [{"from": "2026-07-01T00:00:00Z", "to": None}]},
        "infoLinks": [
            {"title": "Aufzug", "content": "<b>Defekt</b> &amp; gesperrt", "url": "http://x.test"}
        ],
        **extra,
    }


def message(code: int, text: str = "", kind: str = "error") -> Json:
    return {"systemMessages": [{"type": kind, "module": "BROKER", "code": code, "text": text}]}
