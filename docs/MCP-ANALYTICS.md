# CIVITAE MCP analytics

Opt-in production-only configuration: retain existing CIVITAE forensic logging and set CIVITAE_MCP_ANALYTICS=1 plus POSTHOG_PROJECT_API_KEY to the existing US PostHog project's public ingestion key. Never use a personal API key. Disabled by default. No new service or dependency.

civitae_mcp_call uses weighted event_count, minute bucket, server_id=civitae, host=signomy.xyz, operation, result_basis, result, client_family, traffic_class, tool_name, and schema_version. Discovery status is HTTP transport evidence, not JSON-RPC success. Actual invocation comes from audited FastMCP. Do not add successful HTTP tool transport to invocations. Client family is declared UA only; test hints are not proof. One service distinct_id with person processing and geoip disabled; never count users from it.

Only allowlisted dimensions leave CIVITAE. IPs, raw UA, request/edge IDs, principals, auth checks, audit/resource IDs, inputs, outputs, error text and test identifiers stay private. Minute aggregation, at most 1024 active dimension buckets, batches of 100, 30-second interval, bounded timeouts and best-effort delivery. Capacity and delivery failures emit aggregate local warnings; no retry of ambiguous writes. Retain local forensics as source of truth. Validate counts against local records before claiming coverage.

After deployment, compare completed windows with existing SignalAF streams using sum(event_count) rather than count(). Add the source to the ecosystem Scout only after live capture validation. Keep SignalAF SDK event counts separate and preserve the December 1 measurement boundary. No historic backfill or production stress test.
