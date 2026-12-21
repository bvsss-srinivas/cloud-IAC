import shutil
import tempfile
import os
import threading
import uuid
import httpx
import json
from datetime import date, datetime, timezone
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from app.core.config import settings
from app.core.cancel import is_run_active
from app.services.pipeline import execute_pipeline, request_cancel, estimate_pipeline_seconds
from app.services.run_store import list_runs, load_run, save_run
from app.services.benchmark import benchmark_artifacts
from app.utils.command import tool_exists, run_command

app = FastAPI(title="VGR-IaC (Validator-Guided Repair for Infrastructure-as-Code)", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def root():
    return {"service": "VGR-IaC API", "status": "ok", "docs": "/docs", "health": "/api/health"}

@app.get("/api/health")
def health():
    return {"status": "ok", "region": settings.aws_region, "llm_provider": settings.llm_provider, "llm_model": settings.llm_model}

@app.get("/api/aws-status")
def aws_status():
    if not tool_exists("aws"):
        return {"configured": False, "detail": "AWS CLI not found", "region": settings.aws_region}
    env = {"AWS_PROFILE": settings.aws_profile} if settings.aws_profile else None
    result = run_command(["aws", "sts", "get-caller-identity", "--output", "json"], timeout=30, env=env)
    if not result["ok"]:
        return {"configured": False, "detail": result["stderr"] or result["stdout"], "region": settings.aws_region}
    try:
        data = json.loads(result["stdout"])
    except Exception:
        data = {}
    today = date.today()
    quarter_month = ((today.month - 1) // 3) * 3 + 1
    quarter_start = date(today.year, quarter_month, 1)
    cost = run_command([
        "aws", "ce", "get-cost-and-usage",
        "--time-period", f"Start={quarter_start.isoformat()},End={today.isoformat()}",
        "--granularity", "MONTHLY", "--metrics", "UnblendedCost",
        "--region", "us-east-1", "--output", "json",
    ], timeout=45, env=env)
    cost_value, currency = None, "USD"
    cost_detail = "Cost Explorer returned current-quarter account charges."
    if cost["ok"]:
        try:
            cost_data = json.loads(cost["stdout"])
            amounts = [item.get("Total", {}).get("UnblendedCost", {}) for item in cost_data.get("ResultsByTime", [])]
            cost_value = round(sum(float(item.get("Amount", 0)) for item in amounts), 4)
            currency = next((item.get("Unit") for item in amounts if item.get("Unit")), "USD")
        except Exception:
            cost_detail = "Cost Explorer response could not be parsed."
    else:
        cost_detail = (cost["stderr"] or cost["stdout"] or "Cost Explorer unavailable")[-1000:]
    source = "AWS shared profile: " + settings.aws_profile if settings.aws_profile else (
        "Environment variables" if os.getenv("AWS_ACCESS_KEY_ID") else "Verified AWS default credential chain"
    )
    return {
        "configured": True, "region": settings.aws_region, "account_id": data.get("Account"), "arn": data.get("Arn"),
        "credential_source": source, "cost_explorer_ok": cost_value is not None,
        "quarter_start": quarter_start.isoformat(), "quarter_end": today.isoformat(),
        "quarter_to_date_cost": cost_value, "currency": currency, "cost_detail": cost_detail,
    }

@app.get("/api/tools")
def tools():
    names = ["git", "docker", "terraform", "kubectl", "trivy", "checkov", "k6"]
    return {name: tool_exists(name) for name in names}


@app.get("/api/preflight")
def preflight():
    """Full diagnostic check: tools, services, and readiness per deployment target."""
    # --- Tool detection ---
    tool_names = ["git", "docker", "terraform", "kubectl", "trivy", "checkov", "k6", "aws", "minikube"]
    tool_status = {}
    for name in tool_names:
        tool_status[name] = {"installed": tool_exists(name)}

    # --- Docker daemon ---
    docker_running = False
    if tool_status["docker"]["installed"]:
        res = run_command(["docker", "info"], timeout=15)
        docker_running = res["ok"]
    tool_status["docker"]["daemon_running"] = docker_running

    # --- Kubernetes cluster ---
    k8s_reachable = False
    k8s_context = ""
    if tool_status["kubectl"]["installed"]:
        ctx = run_command(["kubectl", "config", "current-context"], timeout=10)
        k8s_context = ctx["stdout"].strip() if ctx["ok"] else ""
        if k8s_context:
            ci = run_command(["kubectl", "cluster-info"], timeout=15)
            k8s_reachable = ci["ok"]
    tool_status["kubectl"]["cluster_reachable"] = k8s_reachable
    tool_status["kubectl"]["context"] = k8s_context

    # --- AWS credentials ---
    aws_ok = False
    aws_account = ""
    if tool_status["aws"]["installed"]:
        env = {"AWS_PROFILE": settings.aws_profile} if settings.aws_profile else None
        sts = run_command(["aws", "sts", "get-caller-identity", "--output", "json"], timeout=30, env=env)
        if sts["ok"]:
            aws_ok = True
            try:
                aws_account = json.loads(sts["stdout"]).get("Account", "")
            except Exception:
                pass
    tool_status["aws"]["authenticated"] = aws_ok
    tool_status["aws"]["account"] = aws_account

    # --- LLM provider ---
    providers = settings.llm_providers
    llm_configured = len(providers) > 0
    llm_provider = providers[0]["name"] if providers else "None"

    # --- Deployment target readiness ---
    targets = {
        "generate-only": {
            "ready": True,
            "label": "Generate & validate only",
            "requirements": ["git"],
            "issues": [],
        },
        "local-k8s": {
            "ready": True,
            "label": "Local Kubernetes",
            "requirements": ["git", "docker", "kubectl"],
            "issues": [],
        },
        "aws-terraform": {
            "ready": True,
            "label": "AWS EC2 via Terraform",
            "requirements": ["git", "docker", "terraform", "aws"],
            "issues": [],
        },
    }
    for tid, t in targets.items():
        for req in t["requirements"]:
            if not tool_status.get(req, {}).get("installed"):
                t["issues"].append(f"{req} is not installed")
                t["ready"] = False
        if tid == "local-k8s":
            if not docker_running:
                t["issues"].append("Docker daemon is not running — start Docker Desktop")
                t["ready"] = False
            if not k8s_reachable:
                t["issues"].append("No Kubernetes cluster reachable — start Minikube or another local cluster")
                t["ready"] = False
        if tid == "aws-terraform":
            if not docker_running:
                t["issues"].append("Docker daemon is not running — start Docker Desktop")
                t["ready"] = False
            if not aws_ok:
                t["issues"].append("AWS credentials not configured — run 'aws configure'")
                t["ready"] = False

    return {
        "tools": tool_status,
        "llm": {"configured": llm_configured, "provider": llm_provider},
        "targets": targets,
    }


@app.get("/api/configuration")
def configuration():
    """Return safe integration metadata. Secret values are never returned."""
    provider_statuses = []
    for provider in settings.llm_providers:
        try:
            response = httpx.get(
                provider["base_url"].rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {provider['api_key']}", "x-api-key": provider["api_key"], "anthropic-version": "2023-06-01"}, timeout=8.0,
            )
            try:
                provider_error = response.json().get("error", "") if not response.is_success else ""
            except Exception:
                provider_error = ""
            provider_statuses.append({
                "id": provider["id"], "provider": provider["name"], "model": provider["model"],
                "base_url": provider["base_url"], "pricing_url": provider["pricing_url"],
                "status": "connected" if response.is_success else "rejected",
                "detail": f"{provider['name']} authenticated successfully." if response.is_success else f"{provider['name']} returned HTTP {response.status_code}: {provider_error or 'authentication rejected'}.",
                "effective_key_length": len(provider["api_key"]),
            })
        except Exception as exc:
            provider_statuses.append({"id": provider["id"], "provider": provider["name"], "model": provider["model"], "base_url": provider["base_url"], "pricing_url": provider["pricing_url"], "status": "unreachable", "detail": f"Could not reach {provider['name']}: {type(exc).__name__}."})
    connection = next((p for p in provider_statuses if p["status"] == "connected"), provider_statuses[0] if provider_statuses else {"status": "not-configured", "detail": "Add at least one supported provider key in backend/.env and restart the backend."})
    input_price, output_price = settings.llm_prices
    return {
        "llm": {
            "provider": settings.llm_provider,
            "key_type": f"{settings.llm_provider} API key" if settings.llm_provider != "None" else "LLM API key",
            "configured": bool(settings.llm_api_key),
            "model": settings.llm_model,
            "base_url": settings.llm_base_url,
            "billing": "Usage-based token billing calculated from actual input and output tokens.",
            "input_price_usd_per_million_tokens": input_price,
            "output_price_usd_per_million_tokens": output_price,
            "pricing_url": settings.llm_providers[0]["pricing_url"] if settings.llm_providers else "",
            "console_url": "https://console.groq.com/keys" if settings.llm_provider == "Groq" else "https://console.x.ai/",
            "connection_status": connection["status"],
            "connection_detail": connection["detail"],
            "providers": provider_statuses,
            "fallback_order": [p["provider"] for p in provider_statuses],
            "configuration_source": "Process environment, backend/.env, or project .env (process environment takes precedence)",
            "effective_key_length": len(settings.llm_api_key),
            "placeholder_detected": "your-actual" in settings.llm_api_key.lower() or settings.llm_api_key.lower().endswith("your-key"),
        },
        "aws": {
            "key_type": "AWS credential provider chain" if not settings.aws_profile else "AWS shared-config profile",
            "configured_profile": bool(settings.aws_profile),
            "profile": settings.aws_profile or "default credential chain",
            "environment_credentials_present": bool(os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("AWS_PROFILE")),
            "billing": "AWS resources are billed by AWS. VGR-IaC displays an engineering estimate; verify actual charges in AWS Cost Explorer.",
            "billing_url": "https://console.aws.amazon.com/costmanagement/home",
        },
        "github": {
            "key_type": "No key required for public repositories",
            "configured": False,
            "billing": "Public Git clone has no GitHub API billing in this workflow.",
        },
        "secrets_policy": "Only configured/not-configured metadata is exposed. API keys and secret values are never returned to the frontend or stored in run artifacts.",
    }

@app.get("/api/runs")
def runs():
    return list_runs()

@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    run = load_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@app.post("/api/runs/{run_id}/benchmark")
def benchmark_existing_run(run_id: str):
    """Measure an existing deployment without recreating its infrastructure."""
    run = load_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    if run.get("demo_data") or run.get("bundled_reference"):
        raise HTTPException(400, "Reference runs cannot be remeasured")
    deployment = run.get("deployment", {})
    if not deployment.get("ok") or not (deployment.get("url") or deployment.get("namespace")):
        raise HTTPException(400, "This run has no healthy measurable deployment")
    measured = benchmark_artifacts(settings.workspace_path / run_id, deployment)
    run["metrics"] = {**run.get("metrics", {}), **measured}
    save_run(run)
    return run

@app.get("/api/runs/{run_id}/artifact")
def artifact_zip(run_id: str):
    run_dir = settings.workspace_path / run_id
    art = run_dir / "artifacts"
    if not art.exists():
        raise HTTPException(404, "Artifacts not found")
    zip_base = run_dir / f"{run_id}-artifacts"
    zip_path = Path(shutil.make_archive(str(zip_base), "zip", art))
    return FileResponse(zip_path, filename=zip_path.name, media_type="application/zip")


@app.get("/api/runs/{run_id}/runtime-logs")
def runtime_logs(run_id: str):
    run = load_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    deployment = run.get("deployment", {})
    bucket = deployment.get("artifact_bucket")
    region = deployment.get("region", settings.aws_region)
    if not bucket:
        return {"available": False, "detail": "This run has no AWS runtime log bucket"}
    env = {"AWS_PROFILE": settings.aws_profile} if settings.aws_profile else None
    result = {"available": True}
    for key, field in [("application.log", "application"), ("bootstrap.log", "bootstrap"), ("container-inspect.json", "container")]:
        item = run_command(["aws", "s3", "cp", f"s3://{bucket}/{key}", "-", "--region", region], timeout=30, env=env)
        result[field] = (item["stdout"] or item["stderr"])[-20000:]
    return result

@app.post("/api/pipeline/start")
def pipeline_start(
    repository_url: str = Form(""),
    deploy_target: str = Form("local-k8s"),
    apply_changes: bool = Form(False),
    run_security: bool = Form(True),
    run_benchmark: bool = Form(True),
    llm_enabled: bool = Form(True),
    repository_zip: UploadFile | None = File(None),
):
    """Start pipeline asynchronously and immediately return run_id for live status polling."""
    upload_path = None
    tmp_dir = None
    if repository_zip:
        if not repository_zip.filename.lower().endswith(".zip"):
            raise HTTPException(400, "Only ZIP uploads are supported")
        tmp_dir = Path(tempfile.mkdtemp(prefix="llmdeploy-"))
        upload_path = tmp_dir / repository_zip.filename
        with upload_path.open("wb") as f:
            shutil.copyfileobj(repository_zip.file, f)
    if not repository_url.strip() and not upload_path:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(400, "Provide a Git repository URL or upload a ZIP")

    run_id = uuid.uuid4().hex[:12]
    repo_name = (
        repository_url.strip().rstrip("/").split("/")[-1].replace(".git", "")
        if repository_url.strip()
        else upload_path.stem
    )
    now = datetime.now(timezone.utc).isoformat()
    options = {
        "deploy_target": deploy_target,
        "apply_changes": apply_changes,
        "run_security": run_security,
        "run_benchmark": run_benchmark,
        "llm_enabled": llm_enabled,
    }
    estimated_seconds = estimate_pipeline_seconds(repository_url.strip() or None, upload_path, options)
    initial_run = {
        "run_id": run_id,
        "status": "running",
        "stage": "initializing",
        "failed_stage": None,
        "cancel_requested": False,
        "estimated_seconds": estimated_seconds,
        "repository_name": repo_name,
        "deploy_target": deploy_target,
        "started_at": now,
        "finished_at": None,
        "error": None,
        "llm_mode": "",
        "artifacts": [],
        "checks": [],
        "metrics": {},
        "analysis": {},
        "deployment": {},
        "llm_metrics": {"calls": [], "call_count": 0, "successful_calls": 0, "failed_calls": 0, "total_latency_ms": 0.0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost_usd": 0.0},
        "improvements": [],
        "stage_history": [{"stage": "initializing", "at": now}],
        "stage_logs": {"initializing": [{"at": now, "message": f"Queued run {run_id} (estimated ~{estimated_seconds}s)"}]},
    }
    save_run(initial_run)
    thread = threading.Thread(
        target=execute_pipeline,
        args=(repository_url.strip() or None, upload_path, options),
        kwargs={"run_id": run_id, "cleanup_dir": tmp_dir},
        daemon=True,
    )
    thread.start()
    return initial_run


@app.post("/api/pipeline/{run_id}/stop")
def pipeline_stop(run_id: str):
    """Request cancellation of a running pipeline, or mark orphaned runs cancelled immediately."""
    request_cancel(run_id)
    run = load_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    if run.get("status") == "running":
        now = datetime.now(timezone.utc).isoformat()
        stage = run.get("stage") or "initializing"
        if not is_run_active(run_id):
            run["status"] = "cancelled"
            run["cancel_requested"] = True
            run["failed_stage"] = stage
            run["error"] = "Pipeline stopped by user (no active worker)."
            run["finished_at"] = now
            run.setdefault("stage_logs", {}).setdefault(stage, []).append({
                "at": now,
                "message": "Marked stopped (worker was no longer active).",
            })
        else:
            run["cancel_requested"] = True
            run.setdefault("stage_logs", {}).setdefault(stage, []).append({
                "at": now,
                "message": "Stop requested by user — terminating current operation...",
            })
        save_run(run)
    return {"ok": True, "run_id": run_id, "cancel_requested": True, "status": run.get("status")}


@app.post("/api/pipeline")
def pipeline(
    repository_url: str = Form(""),
    deploy_target: str = Form("local-k8s"),
    apply_changes: bool = Form(False),
    run_security: bool = Form(True),
    run_benchmark: bool = Form(True),
    llm_enabled: bool = Form(True),
    repository_zip: UploadFile | None = File(None),
):
    upload_path = None
    tmp_dir = None
    try:
        if repository_zip:
            if not repository_zip.filename.lower().endswith(".zip"):
                raise HTTPException(400, "Only ZIP uploads are supported")
            tmp_dir = Path(tempfile.mkdtemp(prefix="llmdeploy-"))
            upload_path = tmp_dir / repository_zip.filename
            with upload_path.open("wb") as f:
                shutil.copyfileobj(repository_zip.file, f)
        if not repository_url.strip() and not upload_path:
            raise HTTPException(400, "Provide a Git repository URL or upload a ZIP")
        options = {
            "deploy_target": deploy_target,
            "apply_changes": apply_changes,
            "run_security": run_security,
            "run_benchmark": run_benchmark,
            "llm_enabled": llm_enabled,
        }
        return execute_pipeline(repository_url.strip() or None, upload_path, options)
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
