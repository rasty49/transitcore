# Changelog

This project follows [semantic versioning](https://semver.org/). Before 1.0, a minor version may change the interface.

## 0.1.0 – 2026-12-27

First version.

- Stops, departures, arrivals, journeys and disruptions from VRR in one typed data model
- Unknown delays, cancellations and missed connections are kept apart
- Deutschlandticket verdict with a reason: `eligible`, `not_eligible` or `unknown`, based on the official tariff of 8 December 2026
- Cache, rate limit, retries and an overall time limit
- `demo` provider: an invented town that works offline
- Command line and REST API
