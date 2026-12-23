# Day 2 — 23 December 2026

## Verified before this release

- Rechecked the existing public health endpoint after an idle period: HTTP 200, `status: ok`, two providers configured, PostgreSQL storage, two internal processes. The single observed end-to-end cold request took 36.33 seconds (network and wake time combined); this is not model latency or a statistically representative benchmark.
- Ran `python -m unittest discover -v`: 21 tests discovered, 20 passed, one skipped because an isolated PostgreSQL integration branch is required.
- Verified the real MCP SDK locally: unauthenticated request 401, initialize, list the three tools, authenticated metrics call.
- Added explicit malformed request rejection before provider contact and an offline-only JSON schema registry. Tests cover malformed roles/content, nonfinite JSON, excessive nesting, and external static/dynamic schema references.
- Added cache fallback regression: forced Gemini 429 twice, successful Groq fallback, recovered Gemini request bypasses cache, next equivalent request hits cache. These are controlled HTTP fixtures, not live provider traffic.

## Evidence from December 22

See the four sanitized live reports in this directory. They record real Gemini/Groq completions, forced fallback and SSE, prompt evaluation (two cases), semantic cache and the synthetic refund flow. No provider billing statement is asserted.

## Remaining validation

Live authenticated MCP handshake and tool call, stronger network and PostgreSQL concurrent test, shadow comparison and A/B checks, browser acceptance, final walkthrough preparation. The free tier sleeps after inactivity; the public URL may incur first-request latency. Send no credentials in chat or source; use the provider's dashboard and the host's secret settings.

No competition submission has been made by the assistant.

## Release and repeated benchmark

- Source commit: `7593e8809175c36a42b22651a81824e775c3aade`; 46 remote blobs matched local hashes and GitHub Actions passed. Render deployment became live at 08:20:47 IST, retaining the same free service and provider configuration.
- [Live release recheck](live-dec23.json): 9/9 passed. Public dashboard/health, two providers listed, MCP unauthorized 401, bounded evaluator team, malformed role and external-reference rejection, Gemini strict-schema output and normal Groq completion both with no fallback. The evaluator team is persisted and budget-limited; its test key was not saved. Authenticated live MCP tool invocation was not attempted because the operator credential was unavailable.
- [Three complete fixture benchmark repeats](benchmark-dec23.json): 750/750 requests complete at 50 concurrent streams, no trace errors; p95 overhead respectively 46.0643, 27.3759 and 22.42 ms. Cloud scheduling varies; no real-provider traffic was used and no hosted/network claim is made.
