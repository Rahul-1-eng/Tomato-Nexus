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

Live MCP handshake and tool call, stronger network and PostgreSQL concurrent test, shadow comparison and A/B checks, browser acceptance, final walkthrough preparation. The free tier sleeps after inactivity; the public URL may incur first-request latency. Send no credentials in chat or source; use the provider's dashboard and the host's secret settings.

No competition submission has been made by the assistant.
