import json
import importlib.util
import platform
import re
import sys
from pathlib import Path
import yaml
from app.utils.command import run_command, tool_exists
from app.services.llm import repair_dockerfile


def build_with_repair(run_dir: Path, analysis: dict, max_attempts: int = 3) -> dict:
    """Build locally and make bounded LLM repairs when Docker reports an error."""
    if not tool_exists("docker"):
        return {"name": "Container build and repair", "ok": True, "skipped": True, "blocking": False, "attempts": [], "detail": "Docker is not installed locally; AWS bootstrap will build and publish diagnostics"}
    # Verify Docker daemon is reachable before attempting a build.
    daemon_check = run_command(["docker", "info"], timeout=30)
    if not daemon_check["ok"]:
        return {"name": "Container build and repair", "ok": False, "blocking": False, "skipped": True, "attempts": [], "detail": "Docker daemon is not running. Start Docker Desktop and retry."}
    artifact = run_dir / "artifacts" / "Dockerfile.generated"
    context_file = run_dir / "deployment_context" / "Dockerfile"
    attempts = []
    seen = set()
    for number in range(1, max_attempts + 1):
        build_cmd = ["docker", "build"]
        if platform.machine().lower() in {"amd64", "x86_64"}:
            build_cmd.extend(["--platform", "linux/amd64"])
        build_cmd.extend(["-t", f"vgriac-validation:{run_dir.name}", "."])
        result = run_command(build_cmd, cwd=run_dir / "deployment_context", timeout=900)
        detail = result["stderr"] or result["stdout"]
        attempts.append({"attempt": number, "ok": result["ok"], "detail": detail[-4000:]})
        if result["ok"]:
            return {"name": "Container build and repair", "ok": True, "blocking": False, "attempts": attempts, "detail": f"Container build succeeded on attempt {number}"}
        current = context_file.read_text(encoding="utf-8", errors="ignore")
        seen.add(current)
        replacement, llm_metric = repair_dockerfile(analysis, current, detail)
        if llm_metric:
            attempts[-1]["llm_metric"] = llm_metric
        if not replacement or replacement in seen:
            break
        artifact.write_text(replacement, encoding="utf-8")
        context_file.write_text(replacement, encoding="utf-8")
    return {"name": "Container build and repair", "ok": False, "blocking": False, "attempts": attempts, "detail": attempts[-1]["detail"] if attempts else "Container build was not attempted"}


def static_validate(run_dir: Path, deploy_target: str = "generate-only", build_image: bool = False) -> list[dict]:
    out = run_dir / "artifacts"
    checks = []

    # Dockerfile sanity: images without CMD/ENTRYPOINT build successfully but never become ready.
    dockerfile = out / "Dockerfile.generated"
    try:
        docker_text = dockerfile.read_text(encoding="utf-8", errors="ignore")
        has_start = any(line.strip().upper().startswith(("CMD ", "ENTRYPOINT ")) for line in docker_text.splitlines())
        checks.append({"name": "Dockerfile startup command", "ok": has_start, "blocking": True, "detail": "CMD/ENTRYPOINT detected" if has_start else "Dockerfile has no CMD or ENTRYPOINT"})
    except Exception as e:
        checks.append({"name": "Dockerfile startup command", "ok": False, "blocking": True, "detail": str(e)})

    if build_image and tool_exists("docker"):
        image_tag = f"vgriac-validation:{run_dir.name}"
        built = run_command(["docker", "build", "-t", image_tag, "."], cwd=run_dir / "deployment_context", timeout=900)
        checks.append({"name": "Container build", "ok": built["ok"], "blocking": True, "detail": built["stderr"] or built["stdout"]})
    elif build_image:
        checks.append({"name": "Container build", "ok": True, "skipped": True, "blocking": False, "detail": "Docker is not installed locally; the AWS bootstrap will build and report diagnostics"})

    # YAML parse
    for rel in ["k8s/deployment.yaml", "k8s/service.yaml"]:
        try:
            list(yaml.safe_load_all((out / rel).read_text(encoding="utf-8")))
            checks.append({"name": f"YAML parse: {rel}", "ok": True, "blocking": True, "detail": "Valid YAML"})
        except Exception as e:
            checks.append({"name": f"YAML parse: {rel}", "ok": False, "blocking": True, "detail": str(e)})

    # terraform fmt/validate
    tf_dir = out / "terraform"
    if tool_exists("terraform"):
        fmt = run_command(["terraform", "fmt", "-no-color", "-check", "-diff"], cwd=tf_dir)
        checks.append({"name": "Terraform format", "ok": fmt["ok"], "blocking": deploy_target == "aws-terraform", "detail": fmt["stderr"] or fmt["stdout"]})
        init = run_command(["terraform", "init", "-no-color", "-backend=false", "-input=false"], cwd=tf_dir, timeout=240)
        checks.append({"name": "Terraform init", "ok": init["ok"], "blocking": deploy_target == "aws-terraform", "detail": init["stderr"] or init["stdout"]})
        if init["ok"]:
            val = run_command(["terraform", "validate", "-no-color", "-json"], cwd=tf_dir)
            detail = val["stdout"] or val["stderr"]
            checks.append({"name": "Terraform validate", "ok": val["ok"], "blocking": deploy_target == "aws-terraform", "detail": detail})
    else:
        checks.append({"name": "Terraform CLI", "ok": deploy_target != "aws-terraform", "blocking": deploy_target == "aws-terraform", "detail": "terraform not found"})

    # kubectl client dry-run where possible
    if tool_exists("kubectl"):
        # Check whether a Kubernetes cluster is reachable before running dry-run.
        cluster_check = run_command(["kubectl", "cluster-info"], timeout=15)
        cluster_up = cluster_check["ok"]
        for rel in ["k8s/deployment.yaml", "k8s/service.yaml"]:
            if cluster_up:
                cmd = ["kubectl", "apply", "--dry-run=client", "--validate=false", "-f", str(out / rel)]
                res = run_command(cmd, timeout=60)
                checks.append({"name": f"kubectl dry-run: {rel}", "ok": res["ok"], "blocking": deploy_target == "local-k8s", "detail": res["stderr"] or res["stdout"]})
            else:
                checks.append({"name": f"kubectl dry-run: {rel}", "ok": True, "skipped": True, "blocking": False, "detail": "Skipped: no Kubernetes cluster is running. Start Minikube or another cluster to enable validation."})
    else:
        checks.append({"name": "kubectl CLI", "ok": deploy_target != "local-k8s", "blocking": deploy_target == "local-k8s", "detail": "kubectl not found"})

    return checks


def security_scan(run_dir: Path) -> list[dict]:
    checks = []
    ctx = run_dir / "deployment_context"
    tf_dir = run_dir / "artifacts" / "terraform"
    k8s_dir = run_dir / "artifacts" / "k8s"

    if tool_exists("trivy"):
        r = run_command(["trivy", "config", "--severity", "HIGH,CRITICAL", "--exit-code", "0", str(run_dir / "artifacts")], timeout=240)
        detail = r["stdout"] or r["stderr"]
        findings = bool(re.search(r"Failures:\s*[1-9]", detail) or re.search(r"Misconfigurations\s*│\s*[1-9]", detail))
        checks.append({"name": "Trivy config scan", "ok": r["ok"], "findings": findings, "blocking": False, "detail": detail})
    else:
        checks.append({"name": "Trivy", "ok": False, "detail": "trivy not found"})

    # Run Checkov with the backend interpreter when installed in its environment.
    # This avoids Windows checkov.cmd selecting a different Python/venv and raising
    # ModuleNotFoundError even though the launcher itself exists.
    if importlib.util.find_spec("checkov.main") is not None:
        runner = "from checkov.main import Checkov; raise SystemExit(Checkov().run())"
        r = run_command([sys.executable, "-c", runner, "-d", str(run_dir / "artifacts"), "--quiet", "--compact", "--soft-fail"], timeout=240)
        detail = r["stdout"] or r["stderr"]
        checks.append({"name": "Checkov IaC scan", "ok": r["ok"], "findings": bool(re.search(r"Failed checks:\s*[1-9]", detail)), "blocking": False, "detail": detail})
    elif tool_exists("checkov"):
        r = run_command(["checkov", "-d", str(run_dir / "artifacts"), "--quiet", "--compact", "--soft-fail"], timeout=240)
        detail = r["stdout"] or r["stderr"]
        checks.append({"name": "Checkov IaC scan", "ok": r["ok"], "findings": bool(re.search(r"Failed checks:\s*[1-9]", detail)), "blocking": False, "detail": detail})
    else:
        checks.append({"name": "Checkov", "ok": False, "detail": "checkov not found"})
    return checks
