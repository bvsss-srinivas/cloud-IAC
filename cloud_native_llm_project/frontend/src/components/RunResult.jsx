import {
  Download,
  CheckCircle2,
  XCircle,
  Cpu,
  PackageCheck,
  ExternalLink,
  Cloud,
  Server,
  Shield,
  Gauge,
  TerminalSquare,
} from "lucide-react";
import { artifactUrl } from "../services/api";
import RunTimeline from "./RunTimeline";

export default function RunResult({ run, compact = false }) {
  if (!run) return null;
  const passed = (run.checks || []).filter((c) => c.ok).length,
    failed = (run.checks || []).filter((c) => !c.ok).length;
  const d = run.deployment || {},
    m = run.metrics || {};
  const generationMode = run.llm_mode?.includes(":")
    ? `${run.llm_mode.split(":")[0]} generated`
    : run.llm_mode === "template-fallback-after-provider-chain"
      ? "Safe template · provider chain unavailable"
      : run.llm_mode === "template-fallback"
        ? "Safe template · AI disabled"
        : run.llm_mode || "—";
  return (
    <div className={`result-stack ${compact ? "compact-result" : ""}`}>
      <div className="card result-hero">
        <div>
          <div className="eyebrow">RUN {run.run_id}</div>
          <h2>{run.repository_name || "Repository deployment"}</h2>
          <p>
            {run.bundled_reference
              ? "Bundled production-reference profile."
              : run.status === "completed"
                ? "Pipeline execution finished."
                : run.error || "Pipeline is running."}
          </p>
        </div>
        <div className="action-row">
          {d.url && (
            <a
              className="button success-btn"
              href={d.url}
              target="_blank"
              rel="noreferrer"
            >
              <ExternalLink size={16} />
              Open app
            </a>
          )}
          {!run.demo_data && !run.bundled_reference && (
            <a className="button secondary" href={artifactUrl(run.run_id)}>
              <Download size={17} />
              Artifacts
            </a>
          )}
        </div>
      </div>
      {!compact && <RunTimeline stage={run.stage} status={run.status} />}
      <div className="stats">
        <div className="stat card">
          <PackageCheck />
          <div>
            <b>{run.artifacts?.length || 0}</b>
            <span>Artifacts</span>
          </div>
        </div>
        <div className="stat card">
          <CheckCircle2 />
          <div>
            <b>{passed}</b>
            <span>Checks passed</span>
          </div>
        </div>
        <div className="stat card">
          <XCircle />
          <div>
            <b>{failed}</b>
            <span>Checks flagged</span>
          </div>
        </div>
        <div className="stat card">
          <Cpu />
          <div>
            <b>{generationMode}</b>
            <span>Generation mode</span>
          </div>
        </div>
      </div>
      <div className="three-col">
        <div className="card">
          <div className="card-title">
            <Cloud size={17} /> Cloud deployment
          </div>
          <div className="kv">
            <span>Target</span>
            <b>{run.deploy_target}</b>
          </div>
          <div className="kv">
            <span>Applied</span>
            <b>{d.applied ? "Yes" : "No"}</b>
          </div>
          <div className="kv">
            <span>Infra verified</span>
            <b>
              {d.infrastructure_ok === true
                ? "Yes"
                : d.infrastructure_ok === false
                  ? "No"
                  : "—"}
            </b>
          </div>
          <div className="kv">
            <span>App reachable</span>
            <b>
              {d.application_reachable === true
                ? "Yes"
                : d.application_reachable === false
                  ? "No"
                  : "—"}
            </b>
          </div>
        </div>
        <div className="card">
          <div className="card-title">
            <Server size={17} /> AWS runtime
          </div>
          <div className="kv">
            <span>Region</span>
            <b>{d.region || "—"}</b>
          </div>
          <div className="kv">
            <span>Instance</span>
            <b>{d.instance_id || "—"}</b>
          </div>
          <div className="kv">
            <span>State</span>
            <b>{d.verification?.state || "—"}</b>
          </div>
          <div className="kv">
            <span>Bootstrap</span>
            <b>{d.bootstrap?.status || "—"}</b>
          </div>
          <div className="kv">
            <span>Public IP</span>
            <b>{d.public_ip || "—"}</b>
          </div>
        </div>
        <div className="card">
          <div className="card-title">
            <Gauge size={17} /> Performance & cost
          </div>
          <div className="kv">
            <span>Avg latency</span>
            <b>
              {m.http_req_duration_avg_ms
                ? `${Number(m.http_req_duration_avg_ms).toFixed(1)} ms`
                : "—"}
            </b>
          </div>
          <div className="kv">
            <span>P95</span>
            <b>
              {m.http_req_duration_p95_ms
                ? `${Number(m.http_req_duration_p95_ms).toFixed(1)} ms`
                : "—"}
            </b>
          </div>
          <div className="kv">
            <span>Error rate</span>
            <b>
              {m.http_req_failed_rate != null
                ? `${(Number(m.http_req_failed_rate) * 100).toFixed(2)}%`
                : "—"}
            </b>
          </div>
          <div className="kv">
            <span>Est. monthly</span>
            <b>
              {m.estimated_monthly_cost_usd != null
                ? `$${Number(m.estimated_monthly_cost_usd).toFixed(2)}`
                : "—"}
            </b>
          </div>
          <div className="kv">
            <span>Est. one quarter</span>
            <b>
              {m.estimated_quarterly_cost_usd != null
                ? `$${Number(m.estimated_quarterly_cost_usd).toFixed(2)}`
                : "—"}
            </b>
          </div>
        </div>
      </div>
      {!compact && (
        <>
          <div className="two-col">
            <div className="card">
              <div className="card-title">Repository intelligence</div>
              <div className="kv">
                <span>Primary language</span>
                <b>{run.analysis?.primary_language || "—"}</b>
              </div>
              <div className="kv">
                <span>Application type</span>
                <b>{run.analysis?.application_type || "—"}</b>
              </div>
              <div className="kv">
                <span>Frameworks</span>
                <b>
                  {(run.analysis?.frameworks || []).join(", ") ||
                    "None detected"}
                </b>
              </div>
              <div className="kv">
                <span>Entrypoint</span>
                <b>
                  {run.analysis?.runtime?.kind === "fastapi"
                    ? `${run.analysis.runtime.fastapi_module}:${run.analysis.runtime.fastapi_object}`
                    : run.analysis?.runtime?.kind === "django"
                      ? `${run.analysis.runtime.django_wsgi_module}:application`
                      : "—"}
                </b>
              </div>
              <div className="kv">
                <span>Files analyzed</span>
                <b>{run.analysis?.file_count ?? "—"}</b>
              </div>
              <div className="kv">
                <span>Databases</span>
                <b>
                  {(run.analysis?.databases || []).join(", ") ||
                    "None detected"}
                </b>
              </div>
            </div>
            <div className="card">
              <div className="card-title">Deployment output</div>
              {d.url && (
                <div className="url-banner">
                  <span>Application URL</span>
                  <a href={d.url} target="_blank" rel="noreferrer">
                    {d.url}
                  </a>
                </div>
              )}
              {d.ec2_console_url && (
                <a
                  className="console-link"
                  href={d.ec2_console_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open this exact EC2 instance in AWS Console{" "}
                  <ExternalLink size={14} />
                </a>
              )}
              <div className="terminal">
                {d.detail || "No deployment output yet."}
              </div>
            </div>
          </div>
          <div className="card security-panel">
            <div className="card-title">
              <Shield size={17} /> Validation & security results{" "}
              <span className="check-count">
                {passed} passed · {failed} flagged
              </span>
            </div>
            <div className="checks check-grid">
              {(run.checks || []).map((c, i) => (
                <details
                  className={`check-card ${c.ok ? "passed" : "flagged"}`}
                  style={{ "--delay": `${i * 55}ms` }}
                  key={i}
                >
                  <summary>
                    {c.ok ? (
                      <CheckCircle2 size={19} className="ok" />
                    ) : (
                      <XCircle size={19} className="bad" />
                    )}
                    <span>
                      <b>{c.name}</b>
                      <small>
                        {c.ok ? "Verified" : "Needs attention"}
                        {c.duration_ms
                          ? ` · ${(c.duration_ms / 1000).toFixed(1)}s`
                          : ""}
                      </small>
                    </span>
                    <span className="slide-hint">Details</span>
                  </summary>
                  <div className="check-detail">
                    <pre>{c.detail || "No output"}</pre>
                  </div>
                </details>
              ))}
              {!run.checks?.length && (
                <p className="muted">No checks recorded.</p>
              )}
            </div>
          </div>
          <div className="two-col">
            <div className="card">
              <div className="card-title">
                <TerminalSquare size={17} /> Application logs
              </div>
              <pre>
                {d.application_log ||
                  "Runtime logs become available after an applied AWS deployment."}
              </pre>
            </div>
            <div className="card">
              <div className="card-title">
                <Server size={17} /> Bootstrap diagnostics
              </div>
              <pre>
                {d.bootstrap_log ||
                  d.bootstrap?.detail ||
                  "No bootstrap diagnostics available."}
              </pre>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
