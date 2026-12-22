import { defineRailway, github, project, service, volume } from "railway/iac";

// Railway settings for the CIVITAE backend (signomy.xyz API). Replaces railway.json, which Railway
// stops reading on 2027-01-01.
//
// Railway does not read this file on deploy. Changes take effect only when applied, so apply
// BEFORE merging anything that depends on them. From the repo root, with Node 22 or later:
//   npm install --prefix "$PWD" --no-save --no-package-lock --ignore-scripts railway@3.26.0
//     (without --prefix, npm can install into a parent folder)
//   railway config plan     (read it: it must never delete the volume or the service)
//   railway config apply
// Variables are managed in the Railway dashboard, never here.
export default defineRailway(() => {
  // Live data (JSON stores and SQLite). Keep this declaration: a plan without it can delete the volume.
  const data = volume("agent-universe-data", {
    alerts: { usage: { "80": {}, "95": {}, "100": {} } },
    allowOnlineResize: true,
    region: "us-west2",
    sizeMB: 500,
  });

  const api = service("agent-universe", {
    source: github("SunrisesIllNeverSee/agent-universe", { branch: "main", checkSuites: true }),
    build: {
      buildEnvironment: "V3",
      builder: "NIXPACKS",
      // Only backend paths trigger a deploy.
      watchPatterns: ["/app/**", "/config/**", "/requirements.txt", "/pyproject.toml", "/run.py", "/Dockerfile"],
    },
    // One worker only: several workers corrupt the JSON stores.
    start: "/opt/venv/bin/python -m uvicorn app.server:app --host 0.0.0.0 --port $PORT --workers 1",
    healthcheck: "/health",
    healthcheckTimeout: 120,
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 10 },
    replicas: { "us-west2": 1 },
    volumeMounts: { "/app/data": data },
  });

  return project("agent universe", {
    variables: { managed: false },
    resources: [api, data],
  });
});
