import { defineRailway, github, project, service, volume } from "railway/iac";

// Railway settings for the CIVITAE backend (signomy.xyz API). Replaces railway.json, which Railway
// stops reading on 2027-01-01.
//
// Merging a change here does NOT change Railway. After merging, run from the repo root:
//   npm install --prefix "$PWD" --no-save --no-package-lock railway   (without --prefix, npm can
//                                                                      install into a parent folder)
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
