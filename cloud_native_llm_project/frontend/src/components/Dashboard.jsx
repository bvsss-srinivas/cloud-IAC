import { useEffect, useId, useState } from 'react'
import { Activity, BarChart3, Cloud, Database, Gauge, Layers3, ShieldCheck, Timer, Zap, BrainCircuit, Files } from 'lucide-react'

function pct(a, b) { return b ? Math.round((a / b) * 100) : 0 }
function duration(run) {
  if (!run?.started_at || !run?.finished_at) return 0
  return Math.max(0, Math.round((new Date(run.finished_at) - new Date(run.started_at)) / 1000))
}

function buildSmoothPath(pts, minY, maxY) {
  if (!pts.length) return ''
  if (pts.length === 1) return `M ${pts[0].x.toFixed(2)},${pts[0].y.toFixed(2)}`
  const clampY = (y) => Math.max(minY, Math.min(maxY, y))
  let d = `M ${pts[0].x.toFixed(2)},${pts[0].y.toFixed(2)}`
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)]
    const p1 = pts[i]
    const p2 = pts[i + 1]
    const p3 = pts[Math.min(pts.length - 1, i + 2)]
    const cp1x = p1.x + (p2.x - p0.x) / 6
    const cp1y = clampY(p1.y + (p2.y - p0.y) / 6)
    const cp2x = p2.x - (p3.x - p1.x) / 6
    const cp2y = clampY(p2.y - (p3.y - p1.y) / 6)
    d += ` C ${cp1x.toFixed(2)},${cp1y.toFixed(2)} ${cp2x.toFixed(2)},${cp2y.toFixed(2)} ${p2.x.toFixed(2)},${p2.y.toFixed(2)}`
  }
  return d
}

function MiniBars({ rows, suffix = '' }) {
  const max = Math.max(1, ...rows.map(x => Number(x.value) || 0))
  return (
    <div className="mini-bars">
      {rows.map((r, i) => (
        <div className="bar-row" key={i} style={{ '--i': i }}>
          <span>{r.label}</span>
          <div className="bar-track">
            <i style={{ '--target-w': `${Math.max(3, ((Number(r.value) || 0) / max) * 100)}%` }} />
          </div>
          <b>{r.value}{suffix}</b>
        </div>
      ))}
    </div>
  )
}

function Donut({ value, label }) {
  const gradId = useId()
  const target = Math.max(0, Math.min(100, Math.round(value || 0)))
  const [displayVal, setDisplayVal] = useState(0)
  const [ringProgress, setRingProgress] = useState(0)

  useEffect(() => {
    const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduced) {
      setDisplayVal(target)
      setRingProgress(target)
      return
    }
    const raf = requestAnimationFrame(() => setRingProgress(target))
    const start = performance.now()
    const dur = 850
    let frameId
    function tick(now) {
      const t = Math.min(1, (now - start) / dur)
      const eased = 1 - Math.pow(1 - t, 3)
      setDisplayVal(Math.round(target * eased))
      if (t < 1) frameId = requestAnimationFrame(tick)
    }
    frameId = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      cancelAnimationFrame(frameId)
    }
  }, [target])

  const r = 40
  const circ = 2 * Math.PI * r
  const offset = circ * (1 - ringProgress / 100)

  return (
    <div className="donut-wrap">
      <div className="donut-svg-wrap">
        <svg viewBox="0 0 100 100" className="donut-svg" aria-label={`${label}: ${target}%`}>
          <defs>
            <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="var(--primary)" />
              <stop offset="100%" stopColor="var(--accent-2)" />
            </linearGradient>
          </defs>
          <circle cx="50" cy="50" r={r} className="donut-track" />
          <circle
            cx="50"
            cy="50"
            r={r}
            className="donut-ring"
            stroke={`url(#${gradId})`}
            strokeDasharray={circ}
            strokeDashoffset={offset}
            transform="rotate(-90 50 50)"
          />
        </svg>
        <span className="donut-center">{displayVal}%</span>
      </div>
      <small>{label}</small>
    </div>
  )
}

function TrendChart({ runs }) {
  const gradId = useId()
  const [hoverIdx, setHoverIdx] = useState(null)
  const slice = runs.slice(0, 10).reverse()
  const values = slice.map(duration)
  const max = Math.max(1, ...values)
  const W = 600, H = 180
  const padLeft = 42, padRight = 16, padTop = 16, padBottom = 16
  const plotW = W - padLeft - padRight
  const plotH = H - padTop - padBottom
  const baseY = H - padBottom

  const pts = values.map((v, i) => ({
    x: values.length < 2 ? padLeft + plotW / 2 : padLeft + (i / (values.length - 1)) * plotW,
    y: baseY - (v / max) * plotH,
    value: v,
    run: slice[i],
  }))
  const linePath = buildSmoothPath(pts, padTop, baseY)
  const firstX = pts[0]?.x ?? padLeft
  const lastX = pts.at(-1)?.x ?? (W - padRight)
  const areaPath = pts.length >= 2 ? `${linePath} L ${lastX.toFixed(2)},${baseY} L ${firstX.toFixed(2)},${baseY} Z` : ''
  const dataKey = values.join(',')
  const active = hoverIdx != null ? pts[hoverIdx] : null

  return (
    <div className="trend-chart" onMouseLeave={() => setHoverIdx(null)}>
      {active && (
        <div
          className="chart-tooltip"
          style={{ left: `${Math.min(86, Math.max(14, (active.x / W) * 100))}%`, top: `${Math.max(10, (active.y / H) * 100 - 12)}%` }}
        >
          <b>{active.run?.run_id || `Run ${hoverIdx + 1}`}</b>
          <span>{active.value}s</span>
        </div>
      )}
      <svg key={dataKey} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" aria-label="Pipeline duration trend">
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--primary)" stopOpacity=".28" />
            <stop offset="65%" stopColor="var(--accent-2)" stopOpacity=".08" />
            <stop offset="100%" stopColor="var(--accent-2)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <line x1={padLeft} y1={baseY} x2={W - padRight} y2={baseY} className="graph-grid" />
        <line x1={padLeft} y1={padTop + plotH / 2} x2={W - padRight} y2={padTop + plotH / 2} className="graph-grid" />
        <line x1={padLeft} y1={padTop} x2={W - padRight} y2={padTop} className="graph-grid" />
        <text x={padLeft - 6} y={padTop + 4} textAnchor="end" className="graph-axis-label">{max}s</text>
        <text x={padLeft - 6} y={baseY + 3} textAnchor="end" className="graph-axis-label">0s</text>
        {areaPath && <path d={areaPath} fill={`url(#${gradId})`} className="trend-area" />}
        {pts.length >= 2 ? (
          <path d={linePath} pathLength="1" fill="none" strokeLinecap="round" strokeLinejoin="round" className="trend-stroke" />
        ) : pts.length === 1 ? (
          <line x1={padLeft} y1={pts[0].y} x2={W - padRight} y2={pts[0].y} className="single-ref-line" />
        ) : null}
        {pts.map((p, i) => (
          <circle
            key={i}
            cx={p.x}
            cy={p.y}
            r={hoverIdx === i ? 5.5 : 3.5}
            style={{ '--i': i }}
            className={`graph-point pop-point ${hoverIdx === i ? 'active' : ''}`}
            strokeWidth="2"
          />
        ))}
        {active && (
          <line x1={active.x} y1={padTop} x2={active.x} y2={baseY} className="chart-crosshair" />
        )}
        {pts.map((p, i) => (
          <rect
            key={`hit-${i}`}
            x={pts.length < 2 ? padLeft : Math.max(padLeft, p.x - plotW / (2 * pts.length))}
            y="0"
            width={pts.length < 2 ? plotW : plotW / pts.length}
            height={H}
            fill="transparent"
            onMouseEnter={() => setHoverIdx(i)}
            style={{ cursor: 'crosshair' }}
          />
        ))}
      </svg>
      <div className="chart-axis"><span>Older</span><span>Recent</span></div>
    </div>
  )
}

function MetricGraph({ values = [], formatter = v => String(v), unitLabel = '', empty = 'No measurements yet' }) {
  const [hoverIdx, setHoverIdx] = useState(null)
  if (!values.length) return <div className="graph-empty">{empty}</div>
  const numeric = values.map(v => Number(v) || 0)
  const rawMax = Math.max(...numeric)
  const rawMin = Math.min(0, ...numeric)
  const max = rawMax > rawMin ? rawMax : rawMin + 1
  const min = rawMin
  const W = 360, H = 160
  const padLeft = 46, padRight = 16, padTop = 16, padBottom = 16
  const plotW = W - padLeft - padRight
  const plotH = H - padTop - padBottom
  const baseY = H - padBottom
  const isSingle = numeric.length < 2

  const pts = numeric.map((v, i) => ({
    x: isSingle ? W - padRight - 18 : padLeft + (i / (numeric.length - 1)) * plotW,
    y: isSingle ? padTop + plotH * 0.45 : baseY - ((v - min) / (max - min || 1)) * plotH,
    value: v,
  }))
  const linePath = buildSmoothPath(pts, padTop, baseY)
  const dataKey = numeric.join(',')
  const lastPt = pts.at(-1)
  const hovered = hoverIdx != null ? pts[hoverIdx] : null
  const fmtAxis = (v) => {
    const rounded = v >= 1000 ? `${(v / 1000).toFixed(1)}k` : Math.round(v)
    return unitLabel ? `${rounded}${unitLabel}` : `${rounded}`
  }

  return (
    <div className="metric-graph" onMouseLeave={() => setHoverIdx(null)}>
      <div className="graph-value">
        <strong>{formatter(hovered ? hovered.value : numeric.at(-1))}</strong>
        <span>
          {hovered ? (
            `point ${hoverIdx + 1} of ${pts.length}`
          ) : isSingle ? (
            <em className="single-measure-pill">1 measurement</em>
          ) : (
            'latest measurement'
          )}
        </span>
      </div>
      <svg key={dataKey} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true">
        <line x1={padLeft} y1={baseY} x2={W - padRight} y2={baseY} className="graph-grid" />
        <line x1={padLeft} y1={padTop + plotH / 2} x2={W - padRight} y2={padTop + plotH / 2} className="graph-grid" />
        <line x1={padLeft} y1={padTop} x2={W - padRight} y2={padTop} className="graph-grid" />
        <text x={padLeft - 6} y={padTop + 4} textAnchor="end" className="graph-axis-label">{fmtAxis(max)}</text>
        <text x={padLeft - 6} y={baseY + 3} textAnchor="end" className="graph-axis-label">{fmtAxis(min)}</text>
        {isSingle ? (
          <line x1={padLeft} y1={lastPt.y} x2={W - padRight} y2={lastPt.y} className="single-ref-line" />
        ) : (
          <path d={linePath} pathLength="1" fill="none" strokeLinecap="round" strokeLinejoin="round" className="graph-line metric-draw" />
        )}
        {lastPt && (
          <circle
            cx={lastPt.x}
            cy={lastPt.y}
            r="9"
            className="pulse-ring"
          />
        )}
        {pts.map((p, i) => (
          <g key={i}>
            <circle
              cx={p.x}
              cy={p.y}
              r={hoverIdx === i ? 5.5 : 4.5}
              strokeWidth="2.5"
              style={{ '--i': i }}
              className={`graph-point pop-point ${hoverIdx === i ? 'active' : ''}`}
            />
            <circle
              cx={p.x}
              cy={p.y}
              r="14"
              fill="transparent"
              onMouseEnter={() => setHoverIdx(i)}
              style={{ cursor: 'pointer' }}
            />
          </g>
        ))}
      </svg>
      <div className="chart-axis"><span>Older</span><span>Recent</span></div>
    </div>
  )
}

function ActivityHeatmap({ runs }) {
  const cells = Array.from({ length: 35 }, (_, i) => {
    const run = runs.length ? runs[i % runs.length] : null
    const score = run ? (run.status === 'completed' ? 3 : 1) : 0
    const dateLabel = run?.started_at ? new Date(run.started_at).toLocaleDateString() : 'No run'
    const tip = run ? `${run.repository_name || run.run_id} · ${run.status} (${dateLabel})` : 'No activity'
    return { score, tip }
  })
  return (
    <div>
      <div className="heatmap">
        {cells.map((c, i) => (
          <i
            key={i}
            style={{ '--i': i }}
            className={`heat-${c.score}`}
            title={c.tip}
            data-tip={c.tip}
          />
        ))}
      </div>
      <div className="heat-legend">
        <span>5 weeks of delivery activity</span>
        <div>Less <i className="heat-0" /><i className="heat-1" /><i className="heat-3" /> More</div>
      </div>
    </div>
  )
}

function PipelineFlow({ current }) {
  const stages = ['Analyze', 'Generate', 'Build', 'Secure', 'Provision', 'Verify']
  const done = current?.status === 'completed'
  const failed = current?.status === 'failed' || current?.status === 'cancelled'
  return (
    <div className="pipeline-flow">
      {stages.map((s, i) => {
        const cls = done ? 'done' : failed && i === stages.length - 1 ? 'failed' : current ? 'active' : ''
        return (
          <div className={`flow-stage ${cls}`} key={s}>
            <span>{i + 1}</span>
            <b>{s}</b>
            {i < stages.length - 1 && <em />}
          </div>
        )
      })}
    </div>
  )
}

export default function Dashboard({ runs = [], current, tools = {}, aws = {}, configuration = {}, onBenchmark, benchmarkBusy = false }) {
  const completed = runs.filter(r => r.status === 'completed').length
  const failed = runs.filter(r => r.status === 'failed').length
  const applied = runs.filter(r => r.deployment?.applied).length
  const reachable = runs.filter(r => r.deployment?.application_reachable).length
  const checks = runs.flatMap(r => r.checks || [])
  const passedChecks = checks.filter(c => c.ok).length
  const targets = ['local-k8s', 'aws-terraform', 'generate-only'].map(t => ({
    label: t.replaceAll('-', ' '),
    value: runs.filter(r => r.deploy_target === t).length,
  }))
  const recentDurations = runs.slice(0, 7).reverse().map((r, i) => ({
    label: r.repository_name?.slice(0, 13) || `Run ${i + 1}`,
    value: duration(r),
  }))
  const langs = {}
  runs.forEach(r => Object.entries(r.analysis?.languages || {}).forEach(([k, v]) => (langs[k] = (langs[k] || 0) + Number(v || 0))))
  const langRows = Object.entries(langs).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([label, value]) => ({ label, value }))
  const installed = Object.values(tools).filter(Boolean).length
  const toolTotal = Object.keys(tools).length || 1
  const m = current?.metrics || {}
  const llmCalls = runs.reduce((n, r) => n + (r.llm_metrics?.call_count || 0), 0)
  const files = runs.reduce((n, r) => n + (r.analysis?.file_count || 0), 0)
  const chronological = runs.slice(0, 10).reverse()
  const latencySeries = chronological.filter(r => r.metrics?.http_req_duration_p95_ms != null).map(r => r.metrics.http_req_duration_p95_ms)
  const tokenSeries = chronological.filter(r => r.llm_metrics?.total_tokens != null).map(r => r.llm_metrics.total_tokens)

  return (
    <section className="dashboard-grid">
      <div className="metric-card card"><Activity /><div><span>Pipeline success</span><strong>{pct(completed, runs.length)}%</strong><small>{completed} completed · {failed} failed</small></div></div>
      <div className="metric-card card"><Cloud /><div><span>Deployments applied</span><strong>{applied}</strong><small>{reachable} externally reachable</small></div></div>
      <div className="metric-card card"><ShieldCheck /><div><span>Checks passing</span><strong>{pct(passedChecks, checks.length)}%</strong><small>{passedChecks}/{checks.length || 0} validation + security</small></div></div>
      <div className="metric-card card"><Layers3 /><div><span>Tool readiness</span><strong>{installed}/{toolTotal}</strong><small>Local deployment toolchain</small></div></div>
      <div className="metric-card card"><BrainCircuit /><div><span>LLM API calls</span><strong>{llmCalls}</strong><small>{configuration?.llm?.providers?.length || 0} configured providers</small></div></div>
      <div className="metric-card card"><Files /><div><span>Files analyzed</span><strong>{files}</strong><small>Across {runs.length} pipeline runs</small></div></div>

      <div className="card chart-card wide graph-card"><div className="visual-kicker">Graph 1 of 3</div><div className="card-title"><BarChart3 size={18} /> Pipeline duration trend <span className="card-meta">last 10 runs</span></div>{recentDurations.length ? <TrendChart runs={runs} /> : <p className="muted">Run pipelines to populate duration analytics.</p>}</div>
      <div className="card chart-card graph-card"><div className="visual-kicker">Graph 2 of 3</div><div className="card-title"><Timer size={18} /> P95 latency trend</div><MetricGraph values={latencySeries} unitLabel=" ms" formatter={v => `${v.toFixed(1)} ms`} empty="Benchmark deployments to build the latency trend." /></div>
      <div className="card chart-card graph-card"><div className="visual-kicker">Graph 3 of 3</div><div className="card-title"><BrainCircuit size={18} /> LLM token usage</div><MetricGraph values={tokenSeries} formatter={v => Math.round(v).toLocaleString()} empty="Run AI-enabled pipelines to populate token usage." /></div>

      <div className="card chart-card wide"><div className="visual-kicker">Chart 1 of 2</div><div className="card-title"><Gauge size={18} /> Quality and reliability</div><div className="donut-grid"><Donut value={pct(completed, runs.length)} label="Runs successful" /><Donut value={pct(passedChecks, checks.length)} label="Checks passed" /><Donut value={pct(reachable, Math.max(1, applied))} label="Apps reachable" /></div></div>

      <div className="card chart-card"><div className="visual-kicker">Chart 2 of 2</div><div className="card-title"><Zap size={18} /> Deployment target mix</div><MiniBars rows={targets} /></div>
      <div className="card chart-card"><div className="card-title"><Database size={18} /> Repository languages</div>{langRows.length ? <MiniBars rows={langRows} /> : <p className="muted">Language distribution appears after repository analysis.</p>}</div>
      <div className="card chart-card"><div className="card-title"><Activity size={18} /> Delivery activity</div><ActivityHeatmap runs={runs} /></div>
      <div className="card chart-card wide"><div className="card-title"><Layers3 size={18} /> Current delivery flow</div><PipelineFlow current={current} /></div>

      <div className="card cloud-card wide"><div className="cloud-head"><div><div className="eyebrow">AWS RUNTIME</div><h3>{aws.configured ? 'AWS credentials verified' : 'AWS not connected'}</h3></div><span className={`cloud-pill ${aws.configured ? 'good' : 'warn'}`}>{aws.configured ? 'CONNECTED' : 'CHECK SETUP'}</span></div><div className="cloud-grid"><div><span>Region</span><b>{current?.deployment?.region || aws.region || '—'}</b></div><div><span>Account</span><b>{current?.deployment?.account_id || aws.account_id || '—'}</b></div><div><span>Instance</span><b>{current?.deployment?.instance_id || '—'}</b></div><div><span>Public IP</span><b>{current?.deployment?.public_ip || '—'}</b></div><div><span>Artifact bucket</span><b>{current?.deployment?.artifact_bucket || '—'}</b></div><div><span>Runtime state</span><b>{current?.deployment?.verification?.state || '—'}</b></div></div>{current?.deployment?.url && <a className="button secondary inline" href={current.deployment.url} target="_blank" rel="noreferrer">Open deployed application</a>}</div>

      <div className="card performance-card"><div className="card-title"><Timer size={18} /> Selected application benchmark</div><div className="perf-grid"><div><span>Avg latency</span><b>{m.http_req_duration_avg_ms != null ? `${Number(m.http_req_duration_avg_ms).toFixed(1)} ms` : '—'}</b></div><div><span>P95 latency</span><b>{m.http_req_duration_p95_ms != null ? `${Number(m.http_req_duration_p95_ms).toFixed(1)} ms` : '—'}</b></div><div><span>Error rate</span><b>{m.http_req_failed_rate != null ? `${(Number(m.http_req_failed_rate) * 100).toFixed(2)}%` : '—'}</b></div><div><span>Throughput</span><b>{m.http_reqs_per_second != null ? `${Number(m.http_reqs_per_second).toFixed(1)} req/s` : '—'}</b></div></div><small className="metric-source">{m.benchmark_source?.startsWith('live-') ? `Measured from ${m.benchmark_requests || 0} live requests` : current?.bundled_reference ? 'Production-reference performance profile' : 'No live measurements stored for this application'}</small>{current && !current.demo_data && !current.bundled_reference && (current.deployment?.url || current.deployment?.namespace) && <button className="button secondary inline" onClick={onBenchmark} disabled={benchmarkBusy}>{benchmarkBusy ? 'Measuring…' : m.http_req_duration_avg_ms != null ? 'Measure again' : 'Measure now'}</button>}</div>
    </section>
  )
}
