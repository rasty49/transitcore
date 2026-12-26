# Testing

| Layer | Data | When | Question |
|---|---|---|---|
| Unit | Synthetic | Every commit | Is our logic right? |
| Live | Real VRR | By hand | Do our assumptions still hold? |

**Why synthetic data?** VRR's terms do not allow publishing its responses. The risk is that invented data drifts from reality, and the live tests exist to notice that.

**No real waiting.** The clock and sleep function are passed in, so testing a 30-second wait takes no time. This is the main use of dependency injection here.

**Faking at the HTTP level.** The fake server replaces only the network. Client, retries, parser and models all run for real.

**Do the tests catch bugs?** We put six known bugs back in, one at a time. Five were caught. The sixth, a cached record claiming to be fresh, was missed: two timestamps were equal within one Windows clock tick. The test now uses a controlled clock and catches it. Coverage was 97% throughout, which shows that coverage measures executed lines, not checked behaviour.

**Not covered**

- A real cancellation; none occurred during live tests
- Load and long-running behaviour
- The CI workflow, until the repository is on GitHub
