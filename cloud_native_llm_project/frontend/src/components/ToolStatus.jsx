import { CircleCheck, CircleX } from 'lucide-react'

export default function ToolStatus({ tools }) {
  return (
    <div className="card tool-card">
      <div className="card-title">Environment readiness</div>
      <div className="tool-grid">
        {Object.entries(tools || {}).map(([name, ok]) => (
          <div className="tool" key={name}>
            {ok ? <CircleCheck size={18} className="ok"/> : <CircleX size={18} className="bad"/>}
            <span>{name}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
