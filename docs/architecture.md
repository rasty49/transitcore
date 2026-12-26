# Architecture

```mermaid
flowchart LR
  CLI --> C[TransitClient]
  API[REST API] --> C
  App[Your code] --> C
  C --> P[Provider]
  P --> F[HttpFetcher: cache, rate limit, retry]
  F --> V[(VRR)]
  P --> X[Parser: JSON to models]
  X --> T[Ticket rules]
```

| Module | Responsibility |
|---|---|
| `client.py` | Public API: checks arguments, turns names into stop IDs |
| `providers/base.py` | Contract and capability list |
| `providers/vrr.py` | Builds VRR requests, handles paging |
| `providers/vrr_parse.py` | Pure functions from JSON to models, no network |
| `http.py` | Cache, rate limit, retries |
| `models.py` | Immutable data models |
| `tickets/` | Deutschlandticket rules and dated exceptions |
| `api.py`, `cli.py` | Thin layers over the client |

**Adding a provider:** subclass `Provider`, list its capabilities, override the matching methods, and register its name in `client.py`. A test checks that the list matches the code.

The reasoning behind the main decisions is in [learning/decisions.md](learning/decisions.md).
