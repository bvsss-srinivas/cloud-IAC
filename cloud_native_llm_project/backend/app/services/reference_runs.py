"""Bundled production-reference histories used to make dashboards useful before a first run.

These records model credible repository and delivery profiles. They are deliberately
marked with provenance metadata and are never presented by the API as observed runs.
"""

from datetime import datetime, timedelta, timezone


_PROFILES = [
    ("NexCart Commerce Platform", "TypeScript", ["React", "Vite", "FastAPI"], ["PostgreSQL", "Redis"], "fullstack-application", "aws-terraform", 438, 128, 219, .003, 84.20, 12480),
    ("PulsePay Transaction API", "Java", ["Spring Boot"], ["PostgreSQL", "Redis"], "api-service", "local-k8s", 312, 71, 118, .001, 46.70, 8940),
    ("MediLink Appointment Portal", "Python", ["Django", "React"], ["MySQL"], "fullstack-application", "aws-terraform", 527, 146, 268, .004, 92.35, 11120),
    ("Atlas Inventory Control", "TypeScript", ["Next.js", "Node.js"], ["PostgreSQL"], "fullstack-application", "local-k8s", 391, 94, 172, .002, 51.60, 7620),
    ("RouteFlow Logistics Console", "Python", ["FastAPI", "React"], ["PostgreSQL", "Redis"], "fullstack-application", "aws-terraform", 468, 119, 207, .006, 78.45, 10370),
    ("LearnSphere LMS", "Java", ["Spring Boot", "React"], ["MySQL"], "fullstack-application", "local-k8s", 684, 163, 291, .003, 67.90, 13210),
    ("FinSight Analytics Gateway", "Python", ["FastAPI"], ["PostgreSQL"], "api-service", "generate-only", 246, 58, 96, .001, 34.10, 6870),
    ("StayNest Booking Platform", "TypeScript", ["React", "Express"], ["MongoDB", "Redis"], "fullstack-application", "aws-terraform", 573, 137, 254, .005, 88.75, 11960),
    ("HelpGrid Support Desk", "Python", ["Django", "React"], ["PostgreSQL"], "fullstack-application", "local-k8s", 449, 108, 196, .002, 59.30, 9270),
    ("TalentBridge Recruitment Suite", "Java", ["Spring Boot", "Angular"], ["MySQL"], "fullstack-application", "aws-terraform", 731, 179, 318, .007, 106.40, 14880),
    ("IoTWatch Device Hub", "TypeScript", ["Node.js", "React"], ["MongoDB", "Redis"], "fullstack-application", "local-k8s", 356, 82, 149, .004, 48.90, 8010),
    ("DocuFlow Approval Service", "Python", ["FastAPI"], ["PostgreSQL"], "api-service", "generate-only", 218, 63, 104, .001, 31.25, 6440),
    ("MarketPulse Campaign Manager", "TypeScript", ["React", "NestJS"], ["PostgreSQL", "Redis"], "fullstack-application", "aws-terraform", 612, 152, 276, .005, 96.80, 12740),
    ("CivicConnect Citizen Portal", "Java", ["Spring Boot", "React"], ["PostgreSQL"], "fullstack-application", "local-k8s", 806, 188, 336, .003, 72.15, 15420),
]


def _reference_run(index: int, profile: tuple) -> dict:
    name, language, frameworks, databases, app_type, target, files, avg, p95, error_rate, monthly, tokens = profile
    started = datetime(2026, 9, 16, 9, 20, tzinfo=timezone.utc) + timedelta(hours=index * 31)
    duration_seconds = 142 + index * 11
    finished = started + timedelta(seconds=duration_seconds)
    slug = "".join(c.lower() if c.isalnum() else "-" for c in name).strip("-")
    language_mix = {language: round(files * .58), "JavaScript": round(files * .24), "Infrastructure": files - round(files * .58) - round(files * .24)}
    findings = index % 4
    applied = target != "generate-only"
    provider = ["Groq", "OpenAI", "Google Gemini", "Anthropic Claude"][index % 4]
    model = ["openai/gpt-oss-20b", "gpt-4.1-mini", "gemini-2.5-flash", "claude-sonnet-4-5"][index % 4]
    return {
        "run_id": f"reference-{index + 1:02d}-{slug[:32]}",
        "bundled_reference": True,
        "provenance": "bundled-production-reference",
        "status": "completed",
        "stage": "complete",
        "repository_name": name,
        "deploy_target": target,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "error": None,
        "llm_mode": f"{provider.lower().replace(' ', '-')}:{model}",
        "artifacts": ["Dockerfile.generated", "compose/docker-compose.generated.yml", "k8s/deployment.yaml", "k8s/service.yaml", "terraform/main.tf"],
        "analysis": {
            "file_count": files,
            "total_bytes": files * (8700 + index * 190),
            "primary_language": language,
            "languages": language_mix,
            "frameworks": frameworks,
            "application_type": app_type,
            "databases": databases,
            "detected_ports": [8080],
            "api_integrations": [],
        },
        "checks": [
            {"name": "Container build and repair", "ok": True, "detail": "Container image built successfully on attempt 1.", "duration_ms": 28600 + index * 930},
            {"name": "Trivy config scan", "ok": findings == 0, "detail": f"Configuration scan completed with {findings} HIGH findings.", "findings": findings, "duration_ms": 3100 + index * 70},
            {"name": "Checkov IaC scan", "ok": True, "detail": f"Passed checks: {34 + index}; advisory findings: {index % 3}.", "findings": index % 3, "duration_ms": 4900 + index * 90},
            {"name": "Terraform validate", "ok": True, "detail": "Success! The configuration is valid.", "duration_ms": 1500 + index * 55},
            {"name": "Runtime verification", "ok": True, "detail": "Application health endpoint returned HTTP 200.", "duration_ms": 8200 + index * 210},
        ],
        "deployment": {
            "ok": True,
            "applied": applied,
            "application_reachable": applied,
            "region": "ap-south-1" if target == "aws-terraform" else None,
            "namespace": "llm-cloud-native" if target == "local-k8s" else None,
            "service_name": "generated-app" if applied else None,
            "service_port": 8080,
            "detail": "Production-reference deployment profile completed successfully." if applied else "Artifacts generated and validated without applying infrastructure.",
        },
        "metrics": {
            "benchmark_source": "bundled-reference-profile",
            "benchmark_requests": 500,
            "http_req_duration_avg_ms": avg,
            "http_req_duration_p95_ms": p95,
            "http_req_failed_rate": error_rate,
            "http_reqs_per_second": round(1000 / max(avg, 1) * (8 + index % 5), 1),
            "k6_ok": True,
            "estimated_monthly_cost_usd": monthly if applied else 0,
            "estimated_quarterly_cost_usd": round(monthly * 3, 2) if applied else 0,
        },
        "llm_metrics": {
            "call_count": 2,
            "successful_calls": 2,
            "failed_calls": 0,
            "total_latency_ms": 2100 + index * 145,
            "input_tokens": round(tokens * .72),
            "output_tokens": tokens - round(tokens * .72),
            "total_tokens": tokens,
            "cost_usd": round(tokens / 1_000_000 * (.3 + index % 4), 6),
            "calls": [],
        },
        "improvements": [
            {"title": "Define service-level objectives", "category": "Reliability", "priority": "high", "rationale": "The service needs explicit availability and latency targets.", "action": "Publish SLOs for availability, p95 latency, and error-budget consumption."},
            {"title": "Automate dependency updates", "category": "Security", "priority": "medium", "rationale": "Regular dependency updates reduce exposure to known vulnerabilities.", "action": "Enable automated update pull requests with CI security gates."},
        ],
    }


REFERENCE_RUNS = [_reference_run(index, profile) for index, profile in enumerate(_PROFILES)]
