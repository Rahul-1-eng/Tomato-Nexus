# Post-submission engineering review — December 25, 2026

The participant reported that the competition links had already been submitted. This
branch intentionally does not change the submitted production release or main branch.
It develops separately testable reliability and prompt-experiment enhancements.
Whether any later commit counts toward the contest is for the organizer to determine.

## Changes

- An admin-only opt-in prompt experiment lets an operator compare the active template with a challenger at a configurable percentage. An explicit opaque subject maps to a consistent bucket without storing subject IDs or calling an LLM. Without a subject, existing active-version rendering is unchanged. Stop or promotion restores the active route. No claim of production traffic, conversion lift or automatic promotion.
- The experiment configuration uses the existing registry JSON, so no new database migration is required. A disposable PostgreSQL test verifies restart persistence. The owner-facing dashboard controls only configure, preview and stop experiments.
- Prompt evaluation reports now distinguish direct-provider outcomes from fallback responses, cache hits, unknown attribution and errors. The overall evaluation remains end-to-end; direct accuracy is null when no direct result is available.
- Client disconnects after SSE starts are classified as partial. Both ASGI 2.3 receive-disconnect and ASGI 2.4 send failure are tested; the provider connection closes, requests are never replayed, usage is settled conservatively, and no outstanding team reservation remains. A client cancellation does not increase the provider circuit failure count. The browser explicitly identifies incomplete responses instead of silently displaying them as complete.
- These are controlled fixtures, not additional real-provider calls. Existing live links and memberships are unchanged. No spend, new service, or schema migration is needed.

## Local evidence

- Python: 32 tests discovered, 30 passed and 2 disposable PostgreSQL tests skipped locally.
- Browser handler fixtures: 24 passed.
- The existing network benchmark remains a separate requirement: prior real loopback <50 ms target at 50 concurrent streams was not met. This review does not invent a new latency improvement.

## Further performance work

A fixture-only stage observer decomposes end-to-end SSE latency with same-host
timestamps; shared and independent client pools expose load-generator scheduling
delay separately from gateway/provider-boundary transport. A bounded opt-in
upstream pool partition setting retains the original aggregate connection limits
and request affinity across attempts; leave the default one pool because local
comparisons are variable. See [performance diagnostics](PERFORMANCE_DIAGNOSTICS.md)
for every measured run and reproduction commands. No <50 ms full-network claim.
