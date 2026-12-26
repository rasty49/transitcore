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

## Ticket rules

The general rules follow public descriptions of the Deutschlandticket. The exceptions in `tickets/reported_exceptions.toml` come from press reports, have dates, and have not been confirmed by Deutsche Bahn.
