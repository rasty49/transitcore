# Providers

## What each one can do

| | `vrr` | `demo` |
|---|---|---|
| Data | Live service of the Verkehrsverbund Rhein-Ruhr | Invented town |
| Network needed | yes | no |
| Stop search, nearby stops | yes | yes |
| Departures and arrivals | yes, 40 at most | yes |
| Journeys between stops | yes, 9 at most | yes |
| Journeys from or to coordinates | yes | no |
| Arrive-by search | yes | yes |
| Live delays | yes, where VRR tracks the vehicle | invented |
| Cancellations | expected format, never seen live | yes |
| Confirmed actual times | no | no |
| Disruption messages | yes, refreshed every 2 minutes | one |

There is no third provider. [Transitous](https://transitous.org/) would be the obvious next one, because it covers more regions.

`Capability.NEARBY in client.capabilities` tells you at runtime whether a provider can answer. A question it cannot answer raises `UnsupportedCapabilityError`.

## Terms of the VRR data

This is our reading of [the agreement](https://www.opendata-oepnv.de/ht/de/standards/nutzungsvereinbarung-api) (version of 16 April 2018, read on 26 December 2026). It is not legal advice.

The server is open without registration for research, testing, development and hobby use. For anything else, write to VRR first.

| Term | How the library follows it |
|---|---|
| Live queries for a user, no systematic retrieval (3.1) | No bulk functions, and the rate limiter is always on |
| No passing on, delete after use (4.4, 4.5) | Answers stay in memory: 20 s for live data, 2 min for messages, 1 h for stops |
| Name the source and add a disclaimer (4.3) | `provenance.attribution` and `source_url` on boards, journeys and disruptions |

The agreement does not mention caches, examples or screenshots. We take the careful view: this repository contains no recorded VRR responses, and all test data is invented.

**If you build on TransitCore, you must show `provenance.attribution` to your users.** `Stop` has no such field, so name the source next to search results as well.

## Cancellations: an unverified assumption

**We have never seen a cancelled trip in a VRR answer.** None occurred during our live tests, and we have no official description of the format. The parser accepts two forms. They come from general knowledge of such systems, not from VRR:

| Field in the answer | Read as cancelled if |
|---|---|
| `isCancelled` | it is `true` |
| `realtimeStatus` | one entry contains `CANCELLED`, such as `TRIP_CANCELLED` |

In a journey, the flag is read on each leg and each stop. On a board, it is read on the departure or arrival.

- **If the assumption is wrong,** a cancelled trip looks like a normal one: `cancelled` is `False`. Nothing warns you.
- **The tests** use invented records with these two fields. They show that the code does what we assume. They do not show that VRR does.
- **Until it is verified,** do not rely on `cancelled` for VRR. Also show your users the messages from `client.disruptions(...)`.

**How to verify it:** when a cancellation is announced elsewhere, run `uv run transitcore departures "NAME OF THE STOP" --json` for that stop. If `cancelled` is `true` for this trip, the assumption holds for boards. If not, the raw answer has to be inspected. When reporting it, name the fields only: the terms do not allow publishing whole answers.

## Ticket rules

They are the same for all providers. See [tickets.md](tickets.md).
