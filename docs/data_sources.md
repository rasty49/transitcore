# Data sources and terms

This is our reading of the terms as of 26 December 2026, not legal advice.

## VRR OpenService

- [API page](https://www.opendata-oepnv.de/ht/de/api), [usage agreement](https://www.opendata-oepnv.de/ht/de/standards/nutzungsvereinbarung-api)
- Open without registration for research, testing, development and hobby use. Anything else needs an email to VRR.

| Term | How we follow it |
|---|---|
| Live queries for a user only, no systematic retrieval (3.1) | No crawling features; rate limiter always on |
| No passing on, delete after use (4.4, 4.5) | In-memory cache only: 20 s for live data, 1 h for stops |
| No recorded responses in this repository | Test payloads are invented and marked as synthetic |
| Name the source and add a disclaimer (4.3) | `provenance.attribution` and `source_url` on boards, journeys and disruptions |

If you build an application on TransitCore, you must show that attribution to your users.

## Deutschlandticket rules

General rules follow public descriptions of the ticket. Exceptions in `reported_exceptions.toml` come from press reports and still need checking against bahn.de.
