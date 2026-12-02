import json
from app.mcp_analytics import McpAnalytics, client_family, project_event


def test_discovery_counts_and_privacy():
    a = McpAnalytics("phc_test", start=False)
    record = {"transport": "http", "method": "POST", "rpc_method": "tools/list",
              "status": 200, "client_family": "mcpbeat", "source_ip": "PRIVATE-IP",
              "principal_id": "PRIVATE-AGENT", "request_id": "PRIVATE-REQUEST",
              "auth_checks": [{"secret": "PRIVATE-KEY"}]}
    a.submit(record)
    a.submit(record)
    rows = a._drain()
    assert len(rows) == 1
    p = rows[0]["properties"]
    assert p["event_count"] == 2 and p["operation"] == "tools_list"
    assert p["traffic_class"] == "monitoring_declared"
    assert p["result_basis"] == "http_status_only"
    assert p["$process_person_profile"] is False
    assert "PRIVATE" not in json.dumps(rows)


def test_tool_transport_not_double_counted():
    http = {"transport": "http", "method": "POST", "rpc_method": "tools/call", "status": 200}
    assert project_event(http) is None
    http["status"] = 403
    assert project_event(http)[1] == "transport_rejected"
    row = {"transport": "mcp", "rpc_method": "tools/call", "tool": "agent.register",
           "outcome": "tool_error", "client_test_run_id": "PRIVATE-HINT"}
    a = McpAnalytics("phc_test", start=False)
    a.submit(row)
    p = a._drain()[0]["properties"]
    assert p["result"] == "error" and p["result_basis"] == "audited_invocation"
    assert p["traffic_class"] == "test_hint" and p["tool_name"] == "agent.register"
    assert "PRIVATE" not in json.dumps(p)


def test_family_is_bounded_and_untrusted():
    assert client_family("mcpbeat/0.1 (+https://mcpbeat.com/bot/)") == "mcpbeat"
    assert client_family("unknown client private-secret") == "unknown"
    assert client_family("mcpbeat-secret") == "unknown"


def test_missing_configuration_is_off(monkeypatch):
    monkeypatch.delenv("CIVITAE_MCP_ANALYTICS", raising=False)
    assert McpAnalytics.from_env() is None
    monkeypatch.setenv("CIVITAE_MCP_ANALYTICS", "1")
    monkeypatch.delenv("POSTHOG_PROJECT_API_KEY", raising=False)
    assert McpAnalytics.from_env() is None


def test_delivery_failure_never_raises_or_discloses_key(caplog):
    a = McpAnalytics("phc_private_test", start=False)
    a.submit({"transport": "http", "method": "POST", "rpc_method": "initialize", "status": 200})
    class Broken:
        def post(self, *args, **kwargs):
            raise RuntimeError("phc_private_test")
    a._flush(Broken())
    assert "mcp_analytics_delivery_failed count=1" in caplog.text
    assert "phc_private_test" not in caplog.text


def test_existing_middleware_exports_only_bounded_counts(tmp_path):
    from fastapi import FastAPI, Request
    from starlette.testclient import TestClient
    from app.forensic_logging import CallSink, ForensicMiddleware

    a = McpAnalytics("phc_test", start=False)
    app = FastAPI()

    @app.post("/mcp")
    async def mcp(request: Request):
        return await request.json()

    app.add_middleware(ForensicMiddleware, router=app.router, sink=CallSink(tmp_path, a))
    res = TestClient(app).post("/mcp", json={"method": "initialize", "params": {"secret": "PRIVATE-BODY"}},
                                headers={"User-Agent": "mcpbeat/0.1 PRIVATE-SUFFIX"})
    assert res.status_code == 200
    rows = a._drain()
    assert len(rows) == 1
    assert rows[0]["properties"]["client_family"] == "mcpbeat"
    assert rows[0]["properties"]["event_count"] == 1
    assert "PRIVATE" not in json.dumps(rows)
