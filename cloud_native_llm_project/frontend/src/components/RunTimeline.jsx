const stages = [
  'repository-analysis',
  'llm-artifact-generation',
  'validation',
  'security-assessment',
  'deployment',
  'benchmarking',
  'complete',
]

export default function RunTimeline({ stage, status }) {
  const current = stages.indexOf(stage)
  return (
    <div className="timeline animated-timeline">
      {stages.map((s, i) => {
        const isFailed = (status === 'failed' || status === 'cancelled') && i === current
        const isDone = status === 'completed' ? i <= current : i < current
        const isActive = status === 'running' && i === current
        const stepClass = isFailed ? 'failed' : isDone ? 'done active' : isActive ? 'active running' : ''
        const connClass =
          status === 'completed'
            ? 'done'
            : i < current
              ? (isActive ? 'flowing' : 'done')
              : 'pending'
        return (
          <div className={`step ${stepClass}`} key={s}>
            <span>{isDone && !isFailed ? '✓' : i + 1}</span>
            <small>{s.replaceAll('-', ' ')}</small>
            {i < stages.length - 1 && (
              <em className={`timeline-connector ${connClass}`} aria-hidden="true" />
            )}
          </div>
        )
      })}
    </div>
  )
}
