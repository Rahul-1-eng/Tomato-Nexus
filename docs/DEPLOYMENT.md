# Deployment and cost-conscious operation

This project requires a real gateway URL accessible to judges until 31 January 2027. A static UI is not a substitute for a working gateway.

## Before deploying

- Create the public repository under the participant's GitHub account. Preserve genuine dates and incremental engineering commits.
- Create separate Gemini and Groq projects or keys with no automatic paid upgrades; verify model availability, quotas, supported tool/stream behavior and token prices from the official provider dashboards.
- Use the existing isolated Tomato Nexus Neon database, not any other project. Apply migrations 001 and 002 only after testing them in a temporary branch. Use a pooled connection string on the deployment host.
- Set a randomly generated admin key and global token/cost ceilings. Never expose these credentials in source, screenshots, or public documentation.

## Processes
The Docker image defaults to the gateway; do not configure other processes with the upstream provider keys.
Gateway: `uvicorn nexus.gateway:app --host 0.0.0.0 --port $PORT`.
Control: `uvicorn nexus.control:app --host 0.0.0.0 --port $PORT` (single replica; durable registry needs 002).
Mock refund agent: `uvicorn nexus.agent:app --host 0.0.0.0 --port $PORT`.
For a single free Render instance, set `NEXUS_MANAGE_CHILDREN=true` and `NEXUS_INTERNAL_SERVICES=true` on the gateway (or run `python -m nexus.launch` locally) to supervise all three processes with loopback isolation. The public gateway exposes authenticated control and synthetic refund routes. Requires migration 002 and separate restricted EVAL_TEAM_KEY and REFUND_TEAM_KEY. This shares compute and failure domain; it is not a multi-instance deployment. Run each independently in production or as separate processes behind a common ingress; do not call the memory adapter a distributed production ledger.

Create restricted evaluation and refund team keys from the admin API. Set only the respective team key for each service.

## Free tier posture
Deploy the static dashboard separately if the API sleeps, with same-origin rewrites to the approved actual gateway URL. Keep API request retries bounded; never retry a potentially charged POST automatically. Avoid blanket five-minute keepalive jobs, because free runtime hours are shared by other services. Verify wake latency proactively before the evaluation window and review account quotas. Do not claim always-on or zero cold-start time.

Deployments, account credentials, real upstream calls and Internet reachability must be verified; this document is not evidence that they already work.

## Independent static frontend (Vercel)

The public dashboard is https://tomato-nexus.vercel.app/. The root `vercel.json` publishes only the `frontend/` directory (no Python compute,
database credentials or environment secrets on Vercel). Import this repository as
an Other/static project, with repository root as the project root and the Hobby
plan for this non-commercial demonstration. The configuration forwards the
existing health, API, chat, control, mock refund and MCP routes to the existing
Render gateway, with no-store response headers for API paths. The static
dashboard/evidence does not wait for Render. Health GETs retry and can be
restarted manually; generation and other mutations never retry automatically.
The REST/SSE gateway still sleeps on Render Free; this design hides no backend
outage and does not guarantee always-on compute. Keep the original direct
gateway URL for API and MCP clients (https://tomato-nexus-gateway.onrender.com/mcp/). Vercel normalizes trailing slashes and proxies its /mcp alias; use the direct gateway if a protocol client does not follow redirects.
