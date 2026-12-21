import json
import shutil
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from app.core.cancel import (
    PipelineCancelled,
    check_cancelled,
    current_run_id,
    is_cancelled,
    register_run,
    request_cancel,
    unregister_run,
)
from app.core.config import settings
from app.services.repository import clone_repository, safe_extract_zip, analyze_repository
from app.services.llm import generate_artifacts, suggest_improvements
from app.services.artifacts import write_bundle
from app.services.validation import static_validate, security_scan, build_with_repair
from app.utils.command import tool_exists
from app.services.deployment import deploy_local_k8s, terraform_action, prepare_aws_terraform
from app.services.benchmark import benchmark_artifacts
from app.services.run_store import save_run

def estimate_pipeline_seconds(repository_url: str | None, upload_path: Path | None, options: dict) -> int:
    """Estimate pipeline runtime in seconds based on source type/size and selected options."""
    est = 6
    if upload_path and upload_path.exists():
        size_mb = upload_path.stat().st_size / (1024 * 1024)
        est += min(45, max(5, int(5 + size_mb * 1.5)))
    elif repository_url:
        est += 18
    if options.get("llm_enabled", True):
        est += 12
    target = options.get("deploy_target", "local-k8s")
    apply_changes = bool(options.get("apply_changes", False))
    est += 8  # static validation
    if apply_changes:
        est += 45  # container build & repair
    if target == "aws-terraform":
        est += 10 + (85 if apply_changes else 0)
    elif target == "local-k8s":
        est += 4 + (25 if apply_changes else 0)
    if options.get("run_security", True):
        est += 15
    if options.get("run_benchmark", True):
        est += 12 if apply_changes else 2
    return est


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def summarize_llm(calls: list[dict]) -> dict:
    return {
        "calls": calls,
        "call_count": len(calls),
        "successful_calls": sum(1 for call in calls if call.get("ok")),
        "failed_calls": sum(1 for call in calls if not call.get("ok")),
        "total_latency_ms": round(sum(float(call.get("latency_ms", 0)) for call in calls), 2),
        "input_tokens": sum(int(call.get("input_tokens", 0)) for call in calls),
        "output_tokens": sum(int(call.get("output_tokens", 0)) for call in calls),
        "total_tokens": sum(int(call.get("total_tokens", 0)) for call in calls),
        "cost_usd": round(sum(float(call.get("cost_usd", 0)) for call in calls), 8),
    }


def execute_pipeline(
    repository_url: str | None,
    upload_path: Path | None,
    options: dict,
    run_id: str | None = None,
    cleanup_dir: Path | None = None,
) -> dict:
    run_id = run_id or uuid.uuid4().hex[:12]
    register_run(run_id)
    run_token = current_run_id.set(run_id)
    run_dir = settings.workspace_path / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    estimated_seconds = estimate_pipeline_seconds(repository_url, upload_path, options)
    run = {
        "run_id": run_id, "status": "running", "stage": "initializing", "failed_stage": None,
        "cancel_requested": False, "estimated_seconds": estimated_seconds, "repository_name": "",
        "deploy_target": options.get("deploy_target", settings.default_deploy_target), "started_at": now_iso(),
        "finished_at": None, "error": None, "llm_mode": "", "artifacts": [], "checks": [],
        "metrics": {}, "analysis": {}, "deployment": {}, "llm_metrics": summarize_llm([]), "improvements": [],
        "stage_history": [{"stage": "initializing", "at": now_iso()}],
        "stage_logs": {"initializing": [{"at": now_iso(), "message": f"Initialized run {run_id} (target={options.get('deploy_target', 'local-k8s')}, apply={bool(options.get('apply_changes', False))}, est={estimated_seconds}s)"}]},
    }

    def add_log(stage_name: str, message: str):
        run.setdefault("stage_logs", {}).setdefault(stage_name, []).append({"at": now_iso(), "message": message})
        save_run(run)

    def check_cancel():
        if is_cancelled(run_id):
            run["cancel_requested"] = True
            raise PipelineCancelled("Pipeline stopped by user.")

    def set_stage(stage_name: str, note: str = ""):
        check_cancel()
        run["stage"] = stage_name
        run["stage_history"].append({"stage": stage_name, "at": now_iso()})
        if note:
            run.setdefault("stage_logs", {}).setdefault(stage_name, []).append({"at": now_iso(), "message": note})
        save_run(run)

    save_run(run)

    try:
        set_stage("repository-analysis", f"Fetching source ({'Git: ' + repository_url if repository_url else 'ZIP upload'})...")
        if repository_url:
            repo_root = clone_repository(repository_url, run_dir)
            run["repository_name"] = repository_url.rstrip("/").split("/")[-1].replace(".git", "")
            add_log("repository-analysis", f"Fetched repository '{run['repository_name']}' into workspace.")
        elif upload_path:
            repo_root = safe_extract_zip(upload_path, run_dir)
            run["repository_name"] = upload_path.stem
            add_log("repository-analysis", f"Extracted ZIP '{upload_path.name}' cleanly.")
        else:
            raise ValueError("Provide repository_url or upload a ZIP repository")

        check_cancel()
        add_log("repository-analysis", "Analyzing language, frameworks, dependencies, and runtime entrypoints...")
        analysis = analyze_repository(repo_root)
        repo_root = Path(analysis["root"])
        run["analysis"] = {k:v for k,v in analysis.items() if k != "key_file_contents"}
        add_log(
            "repository-analysis",
            f"Detected {analysis.get('primary_language', 'Unknown')} ({analysis.get('application_type', 'app')}), "
            f"{analysis.get('file_count', 0)} files, frameworks: {', '.join(analysis.get('frameworks', [])) or 'none'}.",
        )

        set_stage("llm-artifact-generation", "Generating Dockerfile, Kubernetes manifests, Compose, and Terraform...")
        bundle, mode, llm_calls = generate_artifacts(analysis, enabled=options.get("llm_enabled", True))
        run["llm_mode"] = mode
        run["llm_metrics"] = summarize_llm(llm_calls)
        run["artifacts"] = write_bundle(repo_root, run_dir, bundle, analysis)
        if options.get("deploy_target") == "aws-terraform":
            run["analysis"]["aws_application_port"] = prepare_aws_terraform(run_dir, analysis)
        add_log("llm-artifact-generation", f"Generated {len(run['artifacts'])} artifacts via mode '{mode}'.")

        target = options.get("deploy_target", "local-k8s")
        apply_changes = bool(options.get("apply_changes", False))
        validation_target = target if apply_changes else "generate-only"
        set_stage("validation", f"Running validation checks (mode={validation_target}, apply={apply_changes})...")
        if apply_changes:
            add_log("validation", "Running Docker container build & repair (up to 3 attempts)...")
            build_check = build_with_repair(run_dir, analysis, max_attempts=3)
            run["checks"].append(build_check)
            llm_calls.extend(attempt["llm_metric"] for attempt in build_check.get("attempts", []) if attempt.get("llm_metric"))
            run["llm_metrics"] = summarize_llm(llm_calls)
            add_log("validation", f"Container build: {'OK' if build_check.get('ok') else 'Skipped/Failed'} — {(build_check.get('detail') or '')[:160]}")
        check_cancel()
        add_log("validation", "Running Dockerfile, YAML, Terraform, and kubectl static checks...")
        static_checks = static_validate(run_dir, validation_target, build_image=False)
        run["checks"].extend(static_checks)
        add_log("validation", f"Static validation finished ({sum(1 for c in static_checks if c.get('ok'))}/{len(static_checks)} passed).")

        if options.get("run_security", True):
            set_stage("security-assessment", "Running Trivy config scan and Checkov IaC scan...")
            sec_checks = security_scan(run_dir)
            run["checks"].extend(sec_checks)
            add_log("security-assessment", f"Security scans finished: {', '.join(c['name'] + '=' + ('OK' if c.get('ok') else 'Flagged') for c in sec_checks)}.")

        blocking_failures = [check for check in run["checks"] if check.get("blocking") and not check.get("ok") and not check.get("skipped")]
        if blocking_failures:
            names = ", ".join(check["name"] for check in blocking_failures)
            run["validation_warnings"] = names

        set_stage("deployment", f"Executing deployment target '{target}' (apply={apply_changes})...")
        if target == "local-k8s":
            run["deployment"] = deploy_local_k8s(run_dir, f"generated-app:{run_id}", apply_changes, analysis)
        elif target == "aws-terraform":
            run["deployment"] = terraform_action(run_dir, apply_changes)
        else:
            run["deployment"] = {"ok": True, "applied": False, "detail": "Artifacts generated without deployment"}
        add_log("deployment", f"Deployment step {'succeeded' if run['deployment'].get('ok') else 'failed'}: {(run['deployment'].get('detail') or '')[:200]}")

        set_stage("benchmarking", "Running performance/cost metrics and improvement analysis...")
        if options.get("run_benchmark", True):
            run["metrics"] = benchmark_artifacts(run_dir, run["deployment"])
            add_log("benchmarking", "Performance & cost estimation recorded.")

        if options.get("llm_enabled", True):
            check_cancel()
            improvements, improvement_metric = suggest_improvements(analysis, run["checks"], run["deployment"])
            run["improvements"] = improvements or bundle.get("improvements", [])
            (run_dir / "artifacts" / "IMPROVEMENTS.json").write_text(json.dumps(run["improvements"], indent=2), encoding="utf-8")
            if improvement_metric:
                llm_calls.append(improvement_metric)
            run["llm_metrics"] = summarize_llm(llm_calls)
            add_log("benchmarking", f"Generated {len(run['improvements'])} improvement recommendations.")

        deployment_ok = bool(run["deployment"].get("ok"))
        run["status"] = "completed" if deployment_ok else "failed"
        if deployment_ok:
            set_stage("complete", "Pipeline completed successfully.")
        else:
            run["failed_stage"] = "deployment"
            run["error"] = run["deployment"].get("detail", "Deployment failed")
        run["finished_at"] = now_iso()
        save_run(run)
        return run
    except PipelineCancelled as ce:
        run["status"] = "cancelled"
        run["cancel_requested"] = True
        run["failed_stage"] = run.get("stage") or "initializing"
        run["error"] = str(ce)
        add_log(run["failed_stage"], "Pipeline stopped by user.")
        run["finished_at"] = now_iso()
        save_run(run)
        return run
    except Exception as e:
        run["status"] = "failed"
        run["failed_stage"] = run.get("stage") or "unknown"
        run["error"] = f"{e}\n{traceback.format_exc(limit=4)}"
        add_log(run["failed_stage"], f"Error: {e}")
        run["finished_at"] = now_iso()
        save_run(run)
        return run
    finally:
        current_run_id.reset(run_token)
        unregister_run(run_id)
        if cleanup_dir:
            shutil.rmtree(cleanup_dir, ignore_errors=True)
