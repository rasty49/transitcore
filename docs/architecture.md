# Architecture

```mermaid
flowchart LR
  App[Your code] --> C
  CLI[Command line] --> C
  API[REST API] --> C
  C[TransitClient<br>checks questions, finds stops] --> P{Provider}
  P --> D[demo<br>invented town]
  P --> V[vrr<br>builds requests, asks again]
  V --> F[HttpFetcher<br>cache, rate limit, retry] --> S[(VRR server)]
  V --> X[vrr_parse<br>JSON to models]
  X --> T[Ticket rules]
  D --> T
```

| Module | Responsibility |
|---|---|
| `client.py` | Checks arguments, turns names into stop IDs |
| `providers/base.py` | What a provider must offer |
| `providers/vrr.py`, `vrr_parse.py` | Requests, and pure functions from JSON to models |
| `providers/demo.py` | Invented network with a small journey planner |
| `http.py` | Cache, rate limit, retries, time limit |
| `models.py` | Immutable data models |
| `tickets/` | Deutschlandticket rules and dated exceptions |
| `api.py`, `cli.py` | Thin layers over the client |

## Reasons behind it

**Unknown is not zero.** VRR fills its estimate with the timetable for trips it does not track. We accept an estimate only if the record is flagged as live. An early version did not, and showed trains two days ahead as "+0 min".

**A failure is not an empty list.** VRR reports errors with HTTP 200. The parser runs before the cache stores anything, so an error raises and is not remembered.

**Walks move with the vehicle before them.** Footpaths carry no live flag. After a late train they would start before the train arrives, so good connections looked missed.

**UTC inside, German time at the edges.** Python ignores clock changes when it subtracts two times of the same zone: on 29 March 2026, 03:05 minus 01:55 gives 70 minutes instead of 10.

**Providers declare what they can do.** Small typed protocols would be stricter, but users choose the provider at runtime. The cost is that the list and the code could disagree, so a test compares them.

**The verdict has three values.** Yes or no would force a guess for unclear cases.

**One bad record does not hide the others.** It is skipped and logged. If every record is bad, the format has probably changed, and an error is raised.

## Known weak points

- The limiter and the cache live in one process. Several servers would need a shared store.
- Two identical questions at the same moment both reach the provider.
- A name counts as clear if VRR scores it 900 or more. That number comes from a handful of searches.

## Adding a provider

Subclass `Provider`, list its capabilities, override the matching methods and add its name in `client.py`. The tests check that the list matches the code.

## Tests

The tests replace only the network. Client, retries, parser and models all run for real, with invented payloads, because VRR's answers may not be published. The live tests exist to notice when reality differs from the invention.

Coverage did not prove much here. At 97 % coverage, a separate AI reviewer broke the code in 38 targeted ways and the tests noticed one. They now notice 42 of 45, and check exactly what is sent to VRR and what each answer means.
