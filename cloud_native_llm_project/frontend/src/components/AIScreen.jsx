import {
  BrainCircuit,
  KeyRound,
  Timer,
  Coins,
  MessageSquare,
  ShieldCheck,
  Cable,
  ExternalLink,
} from "lucide-react";

export default function AIScreen({
  runs,
  configuration,
  awsStatus = {},
  current,
}) {
  const calls = runs.flatMap((r) =>
    r.demo_data || r.bundled_reference ? [] : r.llm_metrics?.calls || [],
  );
  const input = calls.reduce((n, c) => n + (c.input_tokens || 0), 0),
    output = calls.reduce((n, c) => n + (c.output_tokens || 0), 0);
  const llmCost = calls.reduce((n, c) => n + (c.cost_usd || 0), 0),
    latency = calls.reduce((n, c) => n + (c.latency_ms || 0), 0);
  const llm = configuration?.llm || {},
    aws = configuration?.aws || {},
    quarterEstimate = current?.metrics?.estimated_quarterly_cost_usd;
  const integrations = [
    ...new Map(
      runs
        .flatMap((r) => r.analysis?.api_integrations || [])
        .map((x) => [x.provider, x]),
    ).values(),
  ];
  return (
    <div className="screen-shell">
      <div className="screen-heading">
        <div>
          <div className="eyebrow">AI & BILLING</div>
          <h1>LLM and cloud cost observability</h1>
          <p>
            Measured {llm.provider || "LLM"} usage, verified AWS identity,
            actual Cost Explorer charges and resource-based deployment
            estimates.
          </p>
        </div>
      </div>
      <div className="metric-strip">
        <div className="metric-card card">
          <MessageSquare />
          <div>
            <span>Real {llm.provider || "LLM"} calls</span>
            <strong>{calls.length}</strong>
          </div>
        </div>
        <div className="metric-card card">
          <Timer />
          <div>
            <span>LLM latency</span>
            <strong>{(latency / 1000).toFixed(2)}s</strong>
          </div>
        </div>
        <div className="metric-card card">
          <BrainCircuit />
          <div>
            <span>Total tokens</span>
            <strong>{(input + output).toLocaleString()}</strong>
            <small>Estimated API cost ${llmCost.toFixed(6)}</small>
          </div>
        </div>
        <div className="metric-card card">
          <Coins />
          <div>
            <span>3-month deployment estimate</span>
            <strong>
              {quarterEstimate != null
                ? `$${Number(quarterEstimate).toFixed(2)}`
                : "—"}
            </strong>
            <small>{current?.repository_name || "Select an AWS run"}</small>
          </div>
        </div>
      </div>
      <div className="card panel provider-chain">
        <div className="card-title">
          <BrainCircuit size={18} /> Provider fallback chain{" "}
          <span className="check-count">
            {llm.providers?.length || 0} configured
          </span>
        </div>
        <p className="muted">
          Providers are attempted from left to right. A rejected, rate-limited,
          or unavailable provider automatically hands the request to the next
          configured provider.
        </p>
        <div className="provider-rail">
          {(llm.providers || []).map((p, i) => (
            <div className={`provider-node ${p.status}`} key={p.id}>
              <span>{i + 1}</span>
              <div>
                <b>{p.provider}</b>
                <small>{p.model}</small>
              </div>
              <i>{p.status}</i>
            </div>
          ))}
          {!llm.providers?.length && (
            <div className="empty-inline">
              No provider keys configured. Deterministic templates remain
              available.
            </div>
          )}
        </div>
      </div>
      <div className="two-col">
        <div className="card panel">
          <div className="card-title">
            <KeyRound size={18} /> {llm.provider || "LLM"} integration{" "}
            <span
              className={`connection-pill ${llm.connection_status || "unknown"}`}
            >
              {llm.connection_status || "unknown"}
            </span>
          </div>
          {[
            ["Key loaded", llm.configured ? "Yes" : "No"],
            ["Authentication", llm.connection_detail],
            ["Effective key length", llm.effective_key_length || "—"],
            [
              "Placeholder detected",
              llm.placeholder_detected ? "Yes — remove it" : "No",
            ],
            ["Model", llm.model],
            ["Endpoint", llm.base_url],
            [
              "Input price",
              llm.input_price_usd_per_million_tokens != null
                ? `$${llm.input_price_usd_per_million_tokens}/1M tokens`
                : "See provider",
            ],
            [
              "Output price",
              llm.output_price_usd_per_million_tokens != null
                ? `$${llm.output_price_usd_per_million_tokens}/1M tokens`
                : "See provider",
            ],
            [
              "LLM cost basis",
              "Provider-reported when available; otherwise calculated from actual tokens",
            ],
          ].map(([k, v]) => (
            <div className="kv" key={k}>
              <span>{k}</span>
              <b>{v || "—"}</b>
            </div>
          ))}
          <p className="config-note">{llm.configuration_source}</p>
          {llm.pricing_url && (
            <a
              className="button secondary inline"
              href={llm.pricing_url}
              target="_blank"
              rel="noreferrer"
            >
              Official pricing
            </a>
          )}
        </div>
        <div className="card panel">
          <div className="card-title">
            <ShieldCheck size={18} /> AWS credentials & billing{" "}
            <span
              className={`connection-pill ${awsStatus.configured ? "connected" : "rejected"}`}
            >
              {awsStatus.configured ? "verified" : "unavailable"}
            </span>
          </div>
          {[
            [
              "Authentication",
              awsStatus.configured ? "STS identity verified" : "Not verified",
            ],
            ["Credential source", awsStatus.credential_source || aws.profile],
            ["Account", awsStatus.account_id],
            ["Principal", awsStatus.arn],
            ["Deployment region", awsStatus.region],
            [
              "Quarter period",
              awsStatus.quarter_start
                ? `${awsStatus.quarter_start} → ${awsStatus.quarter_end}`
                : "—",
            ],
            [
              "Actual account cost to date",
              awsStatus.quarter_to_date_cost != null
                ? `${awsStatus.currency || "USD"} ${Number(awsStatus.quarter_to_date_cost).toFixed(4)}`
                : "Unavailable",
            ],
            [
              "Cost Explorer",
              awsStatus.cost_explorer_ok
                ? "Connected"
                : awsStatus.cost_detail || "Unavailable",
            ],
            [
              "Selected deployment / month",
              current?.metrics?.estimated_monthly_cost_usd != null
                ? `$${Number(current.metrics.estimated_monthly_cost_usd).toFixed(2)}`
                : "Select a completed AWS run",
            ],
            [
              "Selected deployment / quarter",
              quarterEstimate != null
                ? `$${Number(quarterEstimate).toFixed(2)}`
                : "Select a completed AWS run",
            ],
          ].map(([k, v]) => (
            <div className="kv" key={k}>
              <span>{k}</span>
              <b>{v || "—"}</b>
            </div>
          ))}
          {aws.billing_url && (
            <a
              className="button secondary inline"
              href={aws.billing_url}
              target="_blank"
              rel="noreferrer"
            >
              AWS Cost Explorer
            </a>
          )}
        </div>
      </div>
      <div className="card panel">
        <div className="card-title">
          <Cable size={18} /> Detected project APIs{" "}
          <span className="check-count">{integrations.length} providers</span>
        </div>
        <p className="muted">
          Static detection uses SDK imports, endpoint domains and
          environment-variable names. Estimates are planning ranges—not
          invoices—and secret values are never stored.
        </p>
        <div className="api-grid">
          {integrations.map((api, i) => (
            <article
              className="api-card"
              key={api.provider}
              style={{ "--delay": `${i * 60}ms` }}
            >
              <div>
                <span className={`confidence ${api.confidence}`}>
                  {api.confidence} confidence
                </span>
                <h3>{api.provider}</h3>
              </div>
              <div className="kv">
                <span>Credential</span>
                <b>{api.key_type}</b>
              </div>
              <div className="kv">
                <span>Billing</span>
                <b>{api.billing_model}</b>
              </div>
              <div className="api-estimate">
                <span>Planning estimate</span>
                <strong>{api.monthly_estimate}</strong>
              </div>
              <a href={api.pricing_url} target="_blank" rel="noreferrer">
                Pricing details <ExternalLink size={13} />
              </a>
            </article>
          ))}
          {!integrations.length && (
            <div className="empty-inline">
              No external API indicators were detected in analyzed repositories.
            </div>
          )}
        </div>
      </div>
      <div className="card panel">
        <div className="card-title">
          <MessageSquare size={18} /> LLM call ledger
        </div>
        <div className="table-head ai-ledger">
          <span>Purpose</span>
          <span>Model</span>
          <span>Input</span>
          <span>Output</span>
          <span>Latency</span>
          <span>Status / cost</span>
        </div>
        {calls.map((c, i) => (
          <div
            className={`table-row ai-ledger ${c.ok ? "" : "call-failed"}`}
            key={i}
          >
            <span>
              <b>{c.purpose}</b>
              {!c.ok && (
                <small title={c.error}>{c.error || "Request failed"}</small>
              )}
            </span>
            <span>{c.model}</span>
            <span>{c.input_tokens}</span>
            <span>{c.output_tokens}</span>
            <span>{Number(c.latency_ms || 0).toFixed(0)} ms</span>
            <span>
              {c.ok ? `$${Number(c.cost_usd || 0).toFixed(6)}` : "FAILED"}
            </span>
          </div>
        ))}
        {!calls.length && (
          <p className="empty-inline">
            No successful LLM inference calls recorded. Resolve the
            authentication status above, restart the backend, and start a new
            run.
          </p>
        )}
      </div>
    </div>
  );
}
