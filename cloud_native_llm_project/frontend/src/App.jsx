import { useEffect, useRef, useState } from 'react'
import { Boxes, LayoutDashboard, Rocket, History, ScanSearch, BrainCircuit, Activity, RefreshCw, ShieldCheck, Sun, Moon, PanelLeft } from 'lucide-react'
import { getRuns, getRun, getTools, getAwsStatus, getConfiguration, startPipelineAsync, stopPipeline, benchmarkRun } from './services/api'
import Dashboard from './components/Dashboard'
import DeploymentScreen from './components/DeploymentScreen'
import RunsScreen from './components/RunsScreen'
import IntelligenceScreen from './components/IntelligenceScreen'
import AIScreen from './components/AIScreen'
import OperationsScreen from './components/OperationsScreen'
import RunResult from './components/RunResult'

const nav = [
  ['overview','Overview',LayoutDashboard], ['deploy','Deploy',Rocket], ['runs','Runs',History],
  ['intelligence','Intelligence',ScanSearch], ['ai','AI & Billing',BrainCircuit], ['operations','Operations',Activity],
]

export default function App(){
  const [tools,setTools]=useState({}), [aws,setAws]=useState({}), [configuration,setConfiguration]=useState({})
  const [runs,setRuns]=useState([]), [current,setCurrent]=useState(null), [screen,setScreen]=useState('overview')
  const [busy,setBusy]=useState(false), [error,setError]=useState('')
  const [theme,setTheme]=useState(()=>localStorage.getItem('cloudforge-theme')||'light')
  const [form,setForm]=useState({repoUrl:'',zip:null,target:'local-k8s',apply:false,security:true,benchmark:true,llm:true})
  const pollTokenRef=useRef(0)

  async function refresh(){
    try{
      const [t,r,a,c]=await Promise.all([getTools(),getRuns(),getAwsStatus(),getConfiguration()])
      setTools(t); setRuns(r); setAws(a); setConfiguration(c)
      setCurrent(previous=>previous?r.find(x=>x.run_id===previous.run_id)||previous:r[0]||null)
    }catch(e){setError(e.message)}
  }
  useEffect(()=>{refresh()},[])
  useEffect(()=>{document.documentElement.dataset.theme=theme;localStorage.setItem('cloudforge-theme',theme)},[theme])

  async function submit(e){
    e.preventDefault(); setBusy(true); setError('')
    const myToken=++pollTokenRef.current
    try{
      const initial=await startPipelineAsync({repository_url:form.repoUrl,repository_zip:form.zip,deploy_target:form.target,apply_changes:String(form.apply),run_security:String(form.security),run_benchmark:String(form.benchmark),llm_enabled:String(form.llm)})
      if(pollTokenRef.current!==myToken)return
      setCurrent(initial)
      let latest=initial
      while(latest.status==='running'){
        await new Promise(r=>setTimeout(r,1200))
        if(pollTokenRef.current!==myToken)return
        latest=await getRun(initial.run_id)
        if(pollTokenRef.current!==myToken)return
        setCurrent(latest)
      }
      await refresh()
      if(pollTokenRef.current!==myToken)return
      if(latest.status==='failed'){
        const failedAt=latest.failed_stage||latest.stage||'unknown'
        const firstLine=(latest.error||'Pipeline failed').split('\n')[0]
        setError(`Failed at stage "${failedAt}": ${firstLine}`)
      }else if(latest.status==='cancelled'){
        setError(`Stopped at stage "${latest.failed_stage||latest.stage||'unknown'}" by user.`)
      }else{
        setScreen('operations')
      }
    }catch(e){if(pollTokenRef.current===myToken)setError(e.message)}finally{if(pollTokenRef.current===myToken)setBusy(false)}
  }

  async function stopCurrent(){
    if(!current?.run_id)return
    try{
      const res=await stopPipeline(current.run_id)
      setCurrent(prev=>prev?{...prev,cancel_requested:true,status:res.status||prev.status}:prev)
      if(res.status==='cancelled'){
        pollTokenRef.current++
        setBusy(false)
        setError(`Stopped at stage "${current.stage||'unknown'}" by user.`)
      }
    }catch(e){setError(e.message)}
  }

  async function resetDeployment(){
    pollTokenRef.current++
    if(current?.status==='running'&&current?.run_id){
      try{await stopPipeline(current.run_id)}catch{}
    }
    setBusy(false)
    setError('')
    setCurrent(null)
    setForm({repoUrl:'',zip:null,target:'local-k8s',apply:false,security:true,benchmark:true,llm:true})
  }

  async function measureCurrent(){
    if(!current)return
    setBusy(true); setError('')
    try{const updated=await benchmarkRun(current.run_id); setCurrent(updated); await refresh()}
    catch(e){setError(e.message)}finally{setBusy(false)}
  }

  const connected=configuration?.llm?.providers?.filter(p=>p.status==='connected')||[]
  return <div className="app-shell"><aside className="sidebar"><div className="side-brand"><div className="brand-mark"><Boxes/></div><div className="side-copy"><strong>VGR-IaC</strong><span>Validator-Guided Repair</span></div></div><div className="side-label"><PanelLeft size={15}/><span>Workspace</span></div><nav>{nav.map(([id,label,Icon])=><button key={id} className={screen===id?'active':''} onClick={()=>setScreen(id)} title={label}><Icon size={19}/><span>{label}</span></button>)}</nav><div className="side-footer"><span className="status-dot"/><div><b>Platform online</b><small>{connected.length} AI provider{connected.length===1?'':'s'} ready</small></div></div></aside><div className="app-content"><header><div><span className="breadcrumb">VGR-IaC / {nav.find(n=>n[0]===screen)?.[1]}</span><h2>{nav.find(n=>n[0]===screen)?.[1]}</h2></div><div className="header-actions"><div className="badge"><ShieldCheck size={15}/>{connected.length?`${connected.length} provider${connected.length===1?'':'s'} ready`:'Deterministic mode'}</div><button className="icon-btn" onClick={refresh} title="Refresh data"><RefreshCw size={16}/></button><button className="icon-btn" onClick={()=>setTheme(theme==='light'?'dark':'light')} title={`Use ${theme==='light'?'dark':'light'} theme`}>{theme==='light'?<Moon size={17}/>:<Sun size={17}/>}</button></div></header><main>
    {screen==='overview'&&<><section className="hero compact"><div className="eyebrow">OPERATIONS CONTROL PLANE</div><h1>Repository to runtime, <em>with operational clarity.</em></h1><p>Delivery health, repository composition, AI usage, cloud resources, security posture and cost in one production dashboard.</p></section><div className="dashboard-shell"><Dashboard runs={runs} current={current} tools={tools} aws={aws} configuration={configuration} onBenchmark={measureCurrent} benchmarkBusy={busy}/>{current&&<RunResult run={current} compact/>}</div></>}
    {screen==='deploy'&&<DeploymentScreen form={form} setForm={setForm} submit={submit} onStop={stopCurrent} onReset={resetDeployment} busy={busy} error={error} tools={tools} current={current}/>} 
    {screen==='runs'&&<RunsScreen runs={runs} current={current} setCurrent={setCurrent}/>} 
    {screen==='intelligence'&&<IntelligenceScreen run={current}/>} 
    {screen==='ai'&&<AIScreen runs={runs} configuration={configuration} awsStatus={aws} current={current}/>} 
    {screen==='operations'&&<OperationsScreen run={current}/>} 
  </main></div></div>
}
