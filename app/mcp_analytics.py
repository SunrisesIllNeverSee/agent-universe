"""Opt-in, bounded operational counts. No forensic identifiers leave CIVITAE."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import logging
import os
import re
import threading

import httpx

log = logging.getLogger("civitae.mcp_analytics")
CAPTURE = "https://us.i.posthog.com/batch/"
FAMILIES = ("mcpbeat", "hostedmcpbot", "rokmcp-collector", "mcptry", "sealkeeper",
            "glama", "serverdex", "smithery", "mcp-inspector", "claude", "codex",
            "chatgpt", "python-httpx", "python-requests", "node", "curl")
MONITORS = frozenset(FAMILIES[:9])
OPS = {"initialize": "initialize", "tools/list": "tools_list",
       "resources/list": "resources_list", "resources/templates/list": "resource_templates_list",
       "prompts/list": "prompts_list", "server/discover": "server_discover"}


def client_family(user_agent: str) -> str:
    value = user_agent[:128].lower()
    return next((f for f in FAMILIES if value == f or value.startswith(f + "/") or
                 value.startswith(f + " ")), "unknown")


def project_event(record: dict) -> tuple | None:
    """Return only allowlisted dimensions; never send a forensic record itself."""
    family = record.get("client_family")
    if family not in FAMILIES:
        family = "unknown"
    traffic = ("test_hint" if record.get("client_test_run_id") or record.get("client_test_suite")
               else "monitoring_declared" if family in MONITORS else "unclassified")
    tool = ""
    if record.get("transport") == "mcp" and record.get("rpc_method") == "tools/call":
        operation = "tools_call"
        result = "success" if record.get("outcome") == "completed" else "error"
        basis = "audited_invocation"
        candidate = record.get("tool")
        tool = candidate if isinstance(candidate, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", candidate) else "unknown"
    elif record.get("transport") == "http" and record.get("method") == "POST":
        method = record.get("rpc_method")
        status = record.get("status")
        if not isinstance(status, int):
            return None
        if method in OPS:
            operation = OPS[method]
        elif method is not None and status >= 400:
            operation = "transport_rejected"
        else:
            return None
        result = "http_success" if 200 <= status < 300 else "http_error"
        basis = "http_status_only"
    else:
        return None
    minute = datetime.now(timezone.utc).replace(second=0, microsecond=0).isoformat()
    return minute, operation, result, basis, family, traffic, tool


class McpAnalytics:
    def __init__(self, key: str, *, start: bool = True):
        self._key = key
        self._counts = Counter()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._dropped = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="civitae-mcp-analytics")
        if start:
            self._thread.start()

    @classmethod
    def from_env(cls):
        if os.environ.get("CIVITAE_MCP_ANALYTICS") != "1":
            return None
        key = os.environ.get("POSTHOG_PROJECT_API_KEY", "")
        if not key.startswith("phc_"):
            log.warning("mcp_analytics_missing_project_ingestion_key")
            return None
        return cls(key)

    def submit(self, record: dict):
        key = project_event(record)
        if key is None:
            return
        with self._lock:
            if self._stop.is_set() or (key not in self._counts and len(self._counts) >= 1024):
                self._dropped += 1
                return
            self._counts[key] += 1

    def _drain(self):
        with self._lock:
            counts, self._counts = self._counts, Counter()
            dropped, self._dropped = self._dropped, 0
        if dropped:
            log.warning("mcp_analytics_capacity_dropped count=%d", dropped)
        batch = []
        for (minute, operation, result, basis, family, traffic, tool), n in counts.items():
            batch.append({"event": "civitae_mcp_call", "timestamp": minute,
                          "properties": {"distinct_id": "civitae-mcp-service",
                                         "$process_person_profile": False, "$geoip_disable": True,
                                         "server_id": "civitae", "host": "signomy.xyz",
                                         "operation": operation, "result": result, "result_basis": basis,
                                         "client_family": family, "attribution_confidence": "declared_ua" if family != "unknown" else "unknown",
                                         "traffic_class": traffic, "tool_name": tool,
                                         "event_count": n, "schema_version": 1}})
        return batch

    def _flush(self, client):
        batch = self._drain()
        for i in range(0, len(batch), 100):
            chunk = batch[i:i + 100]
            try:
                response = client.post(CAPTURE, json={"api_key": self._key, "batch": chunk})
                response.raise_for_status()
            except Exception:
                # Do not log exceptions, response bodies or credentials. No retry
                # of ambiguous delivery; counts remain in private forensic logs.
                log.warning("mcp_analytics_delivery_failed count=%d", sum(x["properties"]["event_count"] for x in chunk))

    def _run(self):
        try:
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as client:
                while not self._stop.wait(30):
                    self._flush(client)
                self._flush(client)
        except Exception:
            log.warning("mcp_analytics_worker_failed")

    def close(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=4)
