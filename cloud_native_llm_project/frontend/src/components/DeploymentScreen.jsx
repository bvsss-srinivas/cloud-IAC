import { useEffect, useState } from 'react'
import { CloudCog, GitBranch, UploadCloud, Play, Square, RotateCcw, CheckCircle2, XCircle, Loader2, Circle, AlertTriangle, Clock, Terminal } from 'lucide-react'
import ToolStatus from './ToolStatus'
import RunResult from './RunResult'

const PIPELINE_STAGES = [
  { id: 'initializing', label: 'Initialize run', desc: 'Preparing run workspace, options, and time estimate.' },
  { id: 'repository-analysis', label: 'Clone & analyze repository', desc: 'Cloning Git repo (with ZIP fallback if large) or extracting ZIP, then scanning language, frameworks, and runtime.' },
  { id: 'llm-artifact-generation', label: 'Generate IaC & Dockerfile', desc: 'Using configured LLM (or safe fallback templates) to generate Dockerfile, Kubernetes YAML, Compose, and Terraform.' },
  { id: 'validation', label: 'Validate build, YAML, Terraform & K8s', desc: 'Running Dockerfile startup check, YAML parse, Terraform fmt/init/validate, kubectl dry-run, and Docker build/repair.' },
  { id: 'security-assessment', label: 'Security scan (Trivy & Checkov)', desc: 'Scanning generated IaC and Dockerfile with Trivy and Checkov for misconfigurations.' },
  { id: 'deployment', label: 'Deploy to target', desc: 'Applying or dry-running deployment to Local Kubernetes, AWS EC2 via Terraform, or Generate-only.' },
  { id: 'benchmarking', label: 'Benchmark & recommendations', desc: 'Running k6/HTTP latency & cost checks and generating AI improvement suggestions.' },
  { id: 'complete', label: 'Complete', desc: 'All selected pipeline stages finished.' },
]

function formatDuration(sec) {
  const s = Math.max(0, Math.round(sec || 0))
  const m = Math.floor(s / 60)
  const rem = s % 60
  return m > 0 ? `${m}m ${String(rem).padStart(2, '0')}s` : `${rem}s`
}

function estimateFormSeconds(form) {
  let est = 6
  if (form.zip) {
    const sizeMb = form.zip.size / (1024 * 1024)
    est += Math.min(45, Math.max(5, Math.round(5 + sizeMb * 1.5)))
  } else if (form.repoUrl?.trim()) {
    est += 18
  } else {
    est += 10
  }
  if (form.llm) est += 12
  est += 8
  if (form.apply) est += 45
  if (form.target === 'aws-terraform') est += 10 + (form.apply ? 85 : 0)
  else if (form.target === 'local-k8s') est += 4 + (form.apply ? 25 : 0)
  if (form.security) est += 15
  if (form.benchmark) est += form.apply ? 12 : 2
  return est
}

function LivePipelineTracker({ run, error, onStop, onReset }) {
  const [selectedStage, setSelectedStage] = useState(null)
  const [nowMs, setNowMs] = useState(() => Date.now())

  useEffect(() => {
    if (run?.status !== 'running') return
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [run?.status, run?.run_id])

  // Auto-follow the active or failed stage unless the user clicked a specific stage
  useEffect(() => {
    setSelectedStage(null)
  }, [run?.run_id])

  if (!run) return null
  const activeStage = run.failed_stage || run.stage || 'initializing'
  const activeIndex = PIPELINE_STAGES.findIndex((s) => s.id === activeStage)
  const historyMap = Object.fromEntries((run.stage_history || []).map((h) => [h.stage, h.at]))
  const startedMs = run.started_at ? new Date(run.started_at).getTime() : nowMs
  const finishedMs = run.finished_at ? new Date(run.finished_at).getTime() : nowMs
  const elapsedSec = Math.max(0, Math.round(((run.status === 'running' ? nowMs : finishedMs) - startedMs) / 1000))
  const estimatedSec = run.estimated_seconds || 45
  const remainingSec = Math.max(0, estimatedSec - elapsedSec)
  const pct = run.status === 'completed'
    ? 100
    : Math.min(96, Math.max(4, Math.round((elapsedSec / Math.max(1, estimatedSec)) * 100)))

  const startedLabel = run.started_at ? new Date(run.started_at).toLocaleTimeString() : '—'
  const failedAt = (run.status === 'failed' || run.status === 'cancelled') ? (run.failed_stage || run.stage || 'unknown') : null
  const inspectedId = selectedStage || activeStage
  const inspectedMeta = PIPELINE_STAGES.find((s) => s.id === inspectedId) || PIPELINE_STAGES[0]
  const inspectedLogs = run.stage_logs?.[inspectedId] || []

  return (
    <div className={`card live-tracker ${run.status === 'failed' ? 'live-tracker-failed' : ''} ${run.status === 'cancelled' ? 'live-tracker-cancelled' : ''}`}>
      <div className="live-tracker-head">
        <div>
          <div className="eyebrow">
            {run.status === 'running' ? 'LIVE PIPELINE PROGRESS' : run.status === 'cancelled' ? 'PIPELINE STOPPED BY USER' : run.status === 'failed' ? 'PIPELINE STOPPED WITH ERROR' : 'PIPELINE COMPLETED'}
          </div>
          <h3>
            {run.repository_name || 'Deployment'} · <code>{run.run_id}</code>
          </h3>
          <small className="muted">
            Started at {startedLabel} · Target: <b>{run.deploy_target}</b> · Current stage: <b>{activeStage}</b>
          </small>
        </div>
        <div className="live-head-actions">
          {run.status === 'running' && onStop && (
            <button
              type="button"
              className="button stop-btn"
              onClick={onStop}
              disabled={Boolean(run.cancel_requested)}
              title="Stop the running pipeline"
            >
              <Square size={13} />
              {run.cancel_requested ? 'Stopping…' : 'Stop pipeline'}
            </button>
          )}
          {onReset && (
            <button
              type="button"
              className="button reset-btn"
              onClick={onReset}
              title="Clear current deployment and start fresh"
            >
              <RotateCcw size={13} />
              Reset
            </button>
          )}
          <span className={`live-pill ${run.status}`}>
            {run.status === 'running' && <Loader2 size={14} className="spin" />}
            {run.status === 'completed' && <CheckCircle2 size={14} />}
            {(run.status === 'failed' || run.status === 'cancelled') && <XCircle size={14} />}
            {run.status === 'cancelled' ? 'STOPPED' : run.status.toUpperCase()}
          </span>
        </div>
      </div>

      <div className="live-timer-bar">
        <div className="live-timer-stats">
          <span><Clock size={13} /> Elapsed: <b>{formatDuration(elapsedSec)}</b></span>
          <span>Estimated total: <b>~{formatDuration(estimatedSec)}</b></span>
          {run.status === 'running' && (
            <span>
              Est. remaining:{' '}
              <b>{remainingSec > 0 ? `~${formatDuration(remainingSec)}` : 'Finishing up…'}</b>
            </span>
          )}
        </div>
        <div className="live-progress-track">
          <div className={`live-progress-fill ${run.status}`} style={{ width: `${pct}%` }} />
        </div>
      </div>

      <div className="live-stage-hint">Click any stage below to inspect what is happening in the background:</div>
      <div className="live-pipeline-track" role="list" aria-label="Pipeline stages">
        {PIPELINE_STAGES.map((s, idx) => {
          const isFailed = (run.status === 'failed' || run.status === 'cancelled') && idx === activeIndex
          const isCurrent = run.status === 'running' && idx === activeIndex
          const isDone =
            run.status === 'completed'
              ? idx <= activeIndex
              : idx < activeIndex
          const state = isFailed ? 'failed' : isCurrent ? 'active' : isDone ? 'done' : 'pending'
          const ts = historyMap[s.id] ? new Date(historyMap[s.id]).toLocaleTimeString() : ''
          const isSelected = inspectedId === s.id
          const connState =
            run.status === 'completed'
              ? 'done'
              : idx < activeIndex - 1
                ? 'done'
                : idx === activeIndex - 1
                  ? (run.status === 'running' ? 'flowing' : isFailed ? 'failed' : 'done')
                  : (idx === activeIndex && run.status === 'running' ? 'flowing' : 'pending')

          return (
            <div className="live-stage-node-wrap" key={s.id} role="listitem">
              <button
                type="button"
                className={`live-stage-item live-stage-node ${state} ${isSelected ? 'selected' : ''}`}
                onClick={() => setSelectedStage(s.id)}
              >
                <span className="live-stage-icon">
                  {state === 'done' && <CheckCircle2 size={16} />}
                  {state === 'active' && <Loader2 size={16} className="spin" />}
                  {state === 'failed' && <XCircle size={16} />}
                  {state === 'pending' && <Circle size={16} />}
                </span>
                <span className="live-stage-label">
                  <b>{idx + 1}. {s.label}</b>
                  <small>{s.id}{ts ? ` · ${ts}` : ''}</small>
                </span>
              </button>
              {idx < PIPELINE_STAGES.length - 1 && (
                <div className={`stage-connector ${connState}`} aria-hidden="true">
                  <span className="stage-connector-fill" />
                  {connState === 'flowing' && <span className="stage-connector-packet" />}
                </div>
              )}
            </div>
          )
        })}
      </div>

      <div className="live-stage-detail">
        <div className="live-stage-detail-head">
          <Terminal size={14} />
          <span>Background activity: <b>{inspectedMeta.label}</b> (<code>{inspectedMeta.id}</code>)</span>
        </div>
        <p className="live-stage-desc">{inspectedMeta.desc}</p>
        {inspectedLogs.length > 0 ? (
          <ul className="live-log-list">
            {inspectedLogs.map((entry, i) => (
              <li key={i}>
                <code>{new Date(entry.at).toLocaleTimeString()}</code>
                <span>{entry.message}</span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="live-log-empty">
            {run.status === 'running' && PIPELINE_STAGES.findIndex((s) => s.id === inspectedId) > activeIndex
              ? 'Waiting for earlier stages to finish…'
              : run.status === 'running' && inspectedId === activeStage
                ? 'Executing in background…'
                : 'No background log entries recorded for this stage.'}
          </div>
        )}
      </div>

      {(run.error || error) && (
        <div className="live-error-box">
          <div className="live-error-title">
            <AlertTriangle size={16} />
            <span>{run.status === 'cancelled' ? 'Stopped at stage:' : 'Error at stage:'} <code>{failedAt || activeStage}</code></span>
          </div>
          <pre>{run.error || error}</pre>
        </div>
      )}
    </div>
  )
}

export default function DeploymentScreen({form, setForm, submit, onStop, onReset, busy, error, tools, current}) {
  const estSeconds = estimateFormSeconds(form)
  const sourceLabel = form.zip
    ? `ZIP (${(form.zip.size / (1024 * 1024)).toFixed(1)} MB)`
    : form.repoUrl?.trim()
      ? 'GitHub repo'
      : 'default source'

  return <><section className="hero compact"><div className="eyebrow">DEPLOYMENT WORKSPACE</div><h1>Generate, provision, <em>deploy and verify.</em></h1><p>Upload a repository, select a target, and follow every build, security, infrastructure, runtime and AI decision.</p></section><div className="workspace"><div className="left"><form className="card launch-card" onSubmit={submit}><div className="card-title"><CloudCog size={19}/> New deployment</div><label>Git repository URL</label><div className="input-wrap"><GitBranch size={18}/><input value={form.repoUrl} onChange={e=>setForm({...form,repoUrl:e.target.value})} placeholder="https://github.com/org/project.git" /></div><div className="divider"><span>or</span></div><label className="dropzone"><UploadCloud size={24}/><span>{form.zip?.name||'Upload repository ZIP'}</span><input type="file" accept=".zip" onChange={e=>setForm({...form,zip:e.target.files?.[0]||null})}/></label><label>Deployment target</label><select value={form.target} onChange={e=>setForm({...form,target:e.target.value})}><option value="local-k8s">Local Kubernetes</option><option value="aws-terraform">AWS EC2 via Terraform</option><option value="generate-only">Generate & validate only</option></select>{[['apply','Apply deployment changes'],['security','Security assessment'],['benchmark','Benchmark application'],['llm','Grok analysis and suggestions']].map(([key,label])=><div className="switch-row" key={key}><span>{label}</span><input type="checkbox" checked={form[key]} onChange={e=>setForm({...form,[key]:e.target.checked})}/></div>)}<div className="est-banner"><Clock size={14}/><span>Estimated duration: <b>~{formatDuration(estSeconds)}</b> ({sourceLabel} · {form.target})</span></div><div className="launch-actions"><button className="button primary" disabled={busy}><Play size={17}/>{busy?'Running pipeline…':'Run automation pipeline'}</button>{busy&&onStop&&<button type="button" className="button stop-btn" onClick={onStop} disabled={Boolean(current?.cancel_requested)}><Square size={15}/>{current?.cancel_requested?'Stopping…':'Stop'}</button>}{onReset&&<button type="button" className="button reset-btn" onClick={onReset} title="Clear deployment and form"><RotateCcw size={15}/>Reset</button>}</div>{error&&<div className="error">{error}</div>}</form><ToolStatus tools={tools}/></div><div className="right">{current?<><LivePipelineTracker run={current} error={error} onStop={onStop} onReset={onReset}/><RunResult run={current}/></>:<div className="card empty"><CloudCog size={42}/><h3>No deployment selected</h3><p>Start a run to see generated artifacts, LLM usage, security findings, infrastructure and runtime results.</p></div>}</div></div></>
}
