// In dev mode Vite proxies /api → http://localhost:8000/api, avoiding CORS.
// VITE_API_URL still overrides this for production or reverse-proxy deployments.
const configuredApi = (import.meta.env.VITE_API_URL || "").trim();
const API = (configuredApi || "/api").replace(/\/$/, "");

export async function getTools() {
  const r = await fetch(`${API}/tools`);
  if (!r.ok) throw new Error("Unable to load tool status");
  return r.json();
}

export async function getAwsStatus() {
  const r = await fetch(`${API}/aws-status`);
  if (!r.ok) throw new Error("Unable to load AWS status");
  return r.json();
}

export async function getConfiguration() {
  const r = await fetch(`${API}/configuration`);
  if (!r.ok) throw new Error("Unable to load integration configuration");
  return r.json();
}

export async function getRuns() {
  const r = await fetch(`${API}/runs`);
  if (!r.ok) throw new Error("Unable to load runs");
  return r.json();
}

export async function getRun(runId) {
  const r = await fetch(`${API}/runs/${runId}`);
  if (!r.ok) throw new Error("Unable to load run status");
  return r.json();
}

export async function benchmarkRun(runId) {
  const r = await fetch(`${API}/runs/${runId}/benchmark`, { method: "POST" });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Unable to benchmark deployment");
  return data;
}

export async function startPipelineAsync(form) {
  const body = new FormData();
  Object.entries(form).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== "")
      body.append(key, value);
  });
  const r = await fetch(`${API}/pipeline/start`, { method: "POST", body });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Failed to start pipeline");
  return data;
}

export async function stopPipeline(runId) {
  const r = await fetch(`${API}/pipeline/${runId}/stop`, { method: "POST" });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Failed to stop pipeline");
  return data;
}

export async function startPipeline(form) {
  const body = new FormData();
  Object.entries(form).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== "")
      body.append(key, value);
  });
  const r = await fetch(`${API}/pipeline`, { method: "POST", body });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || "Pipeline failed");
  return data;
}

export const artifactUrl = (runId) => `${API}/runs/${runId}/artifact`;
