# Async and resilience

## Why async

A request spends nearly all its time waiting for the server. While one coroutine waits at `await`, the event loop runs others, so one thread can serve many requests. Threads would work too, but cost more memory and need more locking.

Async does not speed up computation. Parsing still blocks the loop, which is acceptable for responses of this size.

`async with TransitClient()` guarantees that the connection pool is closed, even after an error.

## Order of the layers

Cache, then rate limiter, then request, with retries around the last two.

- A cache hit costs no rate limit.
- Every retry passes the rate limiter again, so failures cannot turn into a flood.

## Rate limiter: token bucket

The bucket holds up to 5 tokens and refills at 2 per second. A request takes one or waits. This allows short bursts, such as opening a page, and still caps the average.

A caller waits while holding the lock. That is deliberate: it serves callers in order. It works within one process only. Several servers would need a shared store such as Redis.

## Retries

- **Which:** connection problems, 429 and 5xx. A 400 would fail again, so it is not repeated.
- **How long:** a random time up to 2, then 4 seconds. Randomness keeps many clients from retrying at the same moment.
- **`Retry-After`:** obeyed up to 30 seconds. Beyond that the caller gets the error at once.
- **Safe here** because all requests only read data.

## Cache

Entries store raw bytes, so changing a result cannot corrupt the cache. They keep the original fetch time, so old data never looks fresh.

Not solved: two identical requests at the same moment both reach the provider.

## Complexity

| Operation | Cost |
|---|---|
| Cache read or write | O(1), hash map plus linked order |
| Rate limiter | O(1) |
| Parsing | O(n) in records |
| Sorting search results | O(n log n), n is small |
| Ticket verdict | O(legs × exceptions) |

Network time dominates: requests took between 0.15 and 8 seconds.
