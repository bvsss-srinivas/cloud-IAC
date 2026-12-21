import socket
import statistics
import subprocess
import time
from pathlib import Path
import httpx


def _measure_http(url: str, source: str, requests: int = 30) -> dict:
    """Collect actual response-time and error metrics using a persistent client."""
    latencies, failures, statuses = [], 0, []
    started = time.perf_counter()
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for _ in range(requests):
            tick = time.perf_counter()
            try:
                response = client.get(url)
                statuses.append(response.status_code)
                failures += int(response.status_code >= 400)
            except Exception:
                statuses.append(0)
                failures += 1
            latencies.append((time.perf_counter() - tick) * 1000)
    elapsed = max(time.perf_counter() - started, 0.001)
    ordered = sorted(latencies)
    return {
        "k6_ok": failures == 0,
        "benchmark_source": source,
        "benchmark_url": url,
        "benchmark_requests": len(latencies),
        "benchmark_status_codes": {str(code): statuses.count(code) for code in sorted(set(statuses))},
        "http_req_duration_avg_ms": round(statistics.fmean(latencies), 2),
        "http_req_duration_p95_ms": round(ordered[max(0, int(len(ordered) * .95) - 1)], 2),
        "http_req_failed_rate": round(failures / len(latencies), 4),
        "http_reqs_per_second": round(len(latencies) / elapsed, 2),
    }


def _local_kubernetes_benchmark(deployment: dict) -> dict:
    """Measure the deployed ClusterIP through a temporary localhost tunnel."""
    namespace = deployment.get("namespace")
    service = deployment.get("service_name", "generated-app")
    remote_port = int(deployment.get("service_port") or 8000)
    if not namespace or not deployment.get("ok") or not deployment.get("applied"):
        return {"k6_skipped": "No healthy applied Kubernetes service available"}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        local_port = sock.getsockname()[1]
    process = subprocess.Popen(
        ["kubectl", "port-forward", f"service/{service}", f"{local_port}:{remote_port}", "-n", namespace],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    url = f"http://127.0.0.1:{local_port}/"
    latencies, failures = [], 0
    try:
        ready = False
        for _ in range(30):
            if process.poll() is not None:
                break
            try:
                httpx.get(url, timeout=1.0)
                ready = True
                break
            except Exception:
                time.sleep(0.25)
        if not ready:
            return {"k6_ok": False, "benchmark_source": "live-local-http", "benchmark_error": "Kubernetes port-forward did not become ready"}
        return _measure_http(url, "live-local-kubernetes-http")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def benchmark_artifacts(run_dir: Path, deployment: dict) -> dict:
    metrics = {
        "artifact_generation_complete": True,
        "deployment_ok": bool(deployment.get("ok")),
        "deployment_applied": bool(deployment.get("applied")),
    }
    if deployment.get("region"):
        # Transparent engineering estimate for the default demo footprint. It is not a bill quote.
        compute = round(0.0104 * 730, 2)
        storage = round(8 * 0.08, 2)
        database = round(0.017 * 730 + 20 * 0.115, 2) if deployment.get("database_endpoint") else 0
        metrics["estimated_monthly_cost_usd"] = round(compute + storage + database + 0.01, 2)
        metrics["estimated_quarterly_cost_usd"] = round(metrics["estimated_monthly_cost_usd"] * 3, 2)
        metrics["cost_estimate_basis"] = "t3.micro x 730h + 8GB gp3 + minimal S3" + (" + db.t3.micro MySQL + 20GB gp3" if database else "") + "; data transfer and taxes excluded"
    if deployment.get("namespace") and deployment.get("applied"):
        metrics.update(_local_kubernetes_benchmark(deployment))
        return metrics

    url = deployment.get("url")
    if url and deployment.get("ok"):
        metrics.update(_measure_http(url, "live-aws-public-http"))
    else:
        metrics["benchmark_skipped"] = "No healthy externally reachable deployment URL available"
    return metrics
