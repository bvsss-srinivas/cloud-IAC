import { Activity, ShieldCheck, TerminalSquare, Cloud } from 'lucide-react'
import RunResult from './RunResult'

export default function OperationsScreen({run}){
  if(!run)return <div className="screen-shell"><div className="card empty"><Activity size={42}/><h3>No run selected</h3></div></div>
  return <div className="screen-shell"><div className="screen-heading"><div><div className="eyebrow">OPERATIONS</div><h1>Runtime and assurance</h1><p>Deployment health, security, Terraform, cloud resources, logs and performance.</p></div></div><RunResult run={run}/></div>
}
