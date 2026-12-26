# Decisions and alternatives

## One base class with declared capabilities

**Problem:** providers differ. VRR cannot compute reachability.

**Choice:** `Provider` has default methods that raise `UnsupportedCapabilityError`. Each provider overrides what it supports and lists it in `capabilities`.

**Alternative:** one small `Protocol` per ability, checked by mypy. That was the first draft. It only helps when the provider is known while writing the code. Here users write `TransitClient(provider="vrr")`, so the choice happens at runtime.

**Cost:** the list and the code could disagree. A test compares them.

## Unknown is not zero

`delay` is `None` when there is no live data. Turning missing data into 0 would make untracked trains look punctual.

This was a real bug. VRR fills its "estimated" field with the timetable for trips it does not track, so trains two days ahead showed "+0 min". We now accept an estimate only if the record is flagged as monitored.

| Situation | How it appears |
|---|---|
| Event does not exist, e.g. arrival at the first stop | the whole `EventTime` is `None` |
| Timetable only | `scheduled`, delay `None` |
| Live estimate | `predicted` |
| Confirmed | `actual` (no provider supplies this yet) |
| Cancelled | `cancelled`, delay `None` |

"Delayed" is not a status. It depends on a threshold, and that belongs to the application.

## UTC inside, Berlin at the edges

Subtracting two datetimes that share the Berlin zone ignores clock changes in Python: on 29 March 2026, 03:05 minus 01:55 gives 70 minutes instead of 10. In UTC the result is right. Naive datetimes are rejected, because guessing their zone hides mistakes.

## Vague names raise an error

Travelling to the wrong place is worse than an extra question. A name is accepted if VRR scores it 900 or higher, or if it equals the stop's name. The threshold comes from a handful of observed searches, so it is a heuristic.

## Parser separate from network code

`vrr_parse.py` takes a dictionary and returns models. It can be tested without any server, and format changes affect one file.

If one record is malformed it is skipped and logged. If all are malformed, an error is raised, since that probably means the format changed.

## Three-valued ticket verdict

A plain yes or no would have to guess for unclear cases. Exceptions have validity dates and live in a data file, so a timetable change does not require a code change.
