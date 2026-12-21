import json
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse
import httpx
from app.core.cancel import PipelineCancelled, check_cancelled
from app.utils.command import run_command

LANG_BY_EXT = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".java": "Java", ".go": "Go", ".cs": "C#", ".rb": "Ruby",
    ".php": "PHP", ".rs": "Rust", ".cpp": "C++", ".c": "C", ".kt": "Kotlin"
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", "target", "__pycache__"}

API_CATALOG = [
    ("OpenAI", [r"OPENAI_API_KEY", r"api\.openai\.com", r"\bopenai\b"], "OpenAI project API key", "Token based", "$5.00–$60.00", "https://openai.com/api/pricing/"),
    ("xAI Grok", [r"XAI_API_KEY", r"api\.x\.ai", r"\bgrok[-_]"], "xAI API key", "Input/output tokens", "$2.00 input + $6.00 output per 1M tokens (Grok 4.7)", "https://docs.x.ai/developers/pricing"),
    ("Anthropic", [r"ANTHROPIC_API_KEY", r"api\.anthropic\.com", r"\banthropic\b"], "Anthropic API key", "Input/output tokens", "$3.00–$75.00", "https://www.anthropic.com/pricing#api"),
    ("Google Gemini", [r"GEMINI_API_KEY", r"GOOGLE_API_KEY", r"generativelanguage\.googleapis\.com"], "Google AI API key", "Tokens; free and paid tiers", "$0.00–$35.00", "https://ai.google.dev/gemini-api/docs/pricing"),
    ("Stripe", [r"STRIPE_SECRET_KEY", r"api\.stripe\.com", r"\bstripe\b"], "Stripe secret/publishable key", "Per successful transaction", "Volume dependent", "https://stripe.com/pricing"),
    ("Twilio", [r"TWILIO_ACCOUNT_SID", r"api\.twilio\.com", r"\btwilio\b"], "Twilio Account SID + auth token/API key", "Per message/minute", "Usage dependent", "https://www.twilio.com/pricing"),
    ("SendGrid", [r"SENDGRID_API_KEY", r"api\.sendgrid\.com", r"\bsendgrid\b"], "SendGrid API key", "Email volume tier", "$0.00–$89.95+", "https://sendgrid.com/en-us/pricing"),
    ("Google Maps", [r"GOOGLE_MAPS_API_KEY", r"maps\.googleapis\.com"], "Google Maps API key", "Per billable map/request SKU", "Usage dependent", "https://mapsplatform.google.com/pricing/"),
    ("AWS SDK", [r"AWS_ACCESS_KEY_ID", r"\bboto3\b", r"@aws-sdk/", r"software\.amazon\.awssdk"], "AWS credential provider chain", "Per AWS service usage", "Service dependent", "https://aws.amazon.com/pricing/"),
]


def _detect_external_apis(root: Path, files: list[str], key_files: dict[str, str]) -> list[dict]:
    """Best-effort static inventory. It records indicators, never secret values."""
    corpus_parts = list(key_files.values())
    for rel in files[:500]:
        path = root / rel
        if path.suffix.lower() in {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".go", ".rb", ".php", ".env", ".yml", ".yaml"}:
            corpus_parts.append(_read_text(path, 16000))
    corpus = "\n".join(corpus_parts)
    results = []
    for provider, patterns, key_type, billing, estimate, url in API_CATALOG:
        hits = [pattern for pattern in patterns if re.search(pattern, corpus, re.IGNORECASE)]
        if hits:
            results.append({
                "provider": provider, "key_type": key_type, "billing_model": billing,
                "monthly_estimate": estimate, "pricing_url": url,
                "confidence": "high" if len(hits) > 1 else "medium",
                "evidence_count": len(hits),
                "note": "Static estimate only; actual cost depends on requests, tokens, region, tier and negotiated pricing.",
            })
    return results


def _application_root(root: Path) -> Path:
    """Descend through repository wrappers until the actual application root is found."""
    current = root
    markers = {
        "index.html", "package.json", "requirements.txt", "pyproject.toml", "pom.xml",
        "build.gradle", "go.mod", "Cargo.toml", "Dockerfile", "manage.py",
    }
    for _ in range(4):
        if any((current / marker).exists() for marker in markers):
            break
        children = [
            child for child in current.iterdir()
            if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith(".")
        ]
        root_source_files = [
            child for child in current.iterdir()
            if child.is_file() and child.suffix.lower() in LANG_BY_EXT
        ]
        if len(children) != 1 or root_source_files:
            break
        current = children[0]
    return current


def _github_zip_fallback(url: str, destination: Path) -> Path | None:
    """Download a GitHub repo archive ZIP when git clone runs out of memory on large packs."""
    check_cancelled()
    parsed = urlparse(url.strip())
    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1].removesuffix(".git")
    zip_url = f"https://github.com/{owner}/{repo}/archive/HEAD.zip"
    zip_path = destination / f"{repo}-head.zip"
    with httpx.stream("GET", zip_url, follow_redirects=True, timeout=180.0) as resp:
        resp.raise_for_status()
        with zip_path.open("wb") as f:
            for chunk in resp.iter_bytes(chunk_size=65536):
                check_cancelled()
                f.write(chunk)
    try:
        return safe_extract_zip(zip_path, destination)
    finally:
        zip_path.unlink(missing_ok=True)


def clone_repository(url: str, destination: Path) -> Path:
    repo_dir = destination / "repository"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    check_cancelled()
    res = run_command(
        [
            "git", "clone", "--depth=1", "--single-branch",
            "-c", "pack.threads=1",
            "-c", "pack.windowMemory=64m",
            "-c", "pack.packSizeLimit=64m",
            "-c", "core.packedGitLimit=128m",
            url, str(repo_dir),
        ],
        timeout=300,
    )
    if res["ok"]:
        return repo_dir
    if repo_dir.exists():
        shutil.rmtree(repo_dir, ignore_errors=True)
    try:
        fallback_dir = _github_zip_fallback(url, destination)
        if fallback_dir is not None:
            return fallback_dir
    except PipelineCancelled:
        raise
    except Exception:
        pass
    raise RuntimeError(res["stderr"] or res["stdout"] or f"git clone failed for {url}")


def safe_extract_zip(zip_path: Path, destination: Path) -> Path:
    repo_dir = destination / "repository"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.mkdir(parents=True, exist_ok=True)
    root = repo_dir.resolve()
    skip_parts = SKIP_DIRS | {"__MACOSX"}
    with zipfile.ZipFile(zip_path) as zf:
        kept_members = []
        for member in zf.infolist():
            parts = Path(member.filename).parts
            if any(part in skip_parts for part in parts):
                continue
            target = (repo_dir / member.filename).resolve()
            if root not in target.parents and target != root:
                raise ValueError("Unsafe ZIP path detected")
            kept_members.append(member)
        files = [member for member in kept_members if not member.is_dir()]
        if len(files) > 20000:
            raise ValueError("ZIP contains too many files (maximum 20,000)")
        if sum(member.file_size for member in files) > 512 * 1024 * 1024:
            raise ValueError("ZIP expands beyond the 512 MB safety limit")
        zf.extractall(repo_dir, members=kept_members)
    children = [p for p in repo_dir.iterdir() if p.name != "__MACOSX"]
    if len(children) == 1 and children[0].is_dir():
        return children[0]
    return repo_dir


def _read_text(path: Path, max_chars: int = 12000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:max_chars]
    except Exception:
        return ""


def _detect_runtime_environment(root: Path, files: list[str], key_files: dict[str, str]) -> list[dict]:
    """Discover required settings without retaining secret values from the source."""
    discovered: dict[str, dict] = {}
    for rel, content in key_files.items():
        if Path(rel).name.lower() in {".env.example", ".env.sample", "env.example"}:
            for line in content.splitlines():
                match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
                if match:
                    name, value = match.groups()
                    discovered[name.upper()] = {"name": name.upper(), "default": value.strip().strip("'\""), "source": rel}
    for rel in files[:500]:
        if not rel.endswith(".py"):
            continue
        content = _read_text(root / rel, 50000)
        if "BaseSettings" not in content:
            continue
        for match in re.finditer(r"(?m)^\s{4,}([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*[^=\n]+$", content):
            field = match.group(1)
            if field.startswith("_"):
                continue
            name = field.upper()
            discovered.setdefault(name, {"name": name, "default": "", "source": rel})
    for item in discovered.values():
        name = item["name"]
        item["sensitive"] = any(token in name for token in ("SECRET", "PASSWORD", "TOKEN", "API_KEY", "PRIVATE_KEY"))
        if item["sensitive"]:
            item["default"] = ""
    return sorted(discovered.values(), key=lambda item: item["name"])


def _module_name(root: Path, path: Path) -> str:
    return ".".join(path.relative_to(root).with_suffix("").parts)


def _detect_python_runtime(root: Path) -> dict:
    runtime = {
        "kind": "python",
        "port": 8000,
        "fastapi_module": "",
        "fastapi_object": "",
        "django_manage_py": "",
        "django_settings_module": "",
        "django_wsgi_module": "",
    }
    python_files = [
        path for path in root.rglob("*.py")
        if not any(part in SKIP_DIRS for part in path.parts)
    ]

    for path in python_files:
        text = _read_text(path, max_chars=50000)
        match = re.search(r"(?m)^\s*([A-Za-z_]\w*)\s*(?::[^=]+)?=\s*FastAPI\s*\(", text)
        if match:
            runtime.update({
                "kind": "fastapi",
                "fastapi_module": _module_name(root, path),
                "fastapi_object": match.group(1),
            })
            break

    manage_files = [path for path in python_files if path.name == "manage.py"]
    wsgi_files = [path for path in python_files if path.name == "wsgi.py"]
    if manage_files or wsgi_files:
        manage = min(manage_files, key=lambda path: len(path.parts)) if manage_files else None
        settings_module = ""
        wsgi_module = ""
        for path in wsgi_files:
            text = _read_text(path, max_chars=20000)
            match = re.search(r"DJANGO_SETTINGS_MODULE\s*['\"]?\s*,\s*['\"]([^'\"]+)", text)
            if match:
                settings_module = match.group(1)
                wsgi_module = _module_name(root, path)
                break
        if not wsgi_module and wsgi_files:
            wsgi_module = _module_name(root, wsgi_files[0])
        if not settings_module and wsgi_module.endswith(".wsgi"):
            settings_module = f"{wsgi_module[:-5]}.settings"
        runtime.update({
            "kind": "django",
            "django_manage_py": str(manage.relative_to(root)).replace("\\", "/") if manage else "manage.py",
            "django_settings_module": settings_module,
            "django_wsgi_module": wsgi_module,
        })
    return runtime


def _detect_services(root: Path) -> dict:
    frontend_root = None
    for manifest in root.rglob("package.json"):
        if any(part in SKIP_DIRS for part in manifest.parts):
            continue
        text = _read_text(manifest).lower()
        if '"react"' in text or '"vite"' in text:
            frontend_root = manifest.parent
            break

    backend_root = None
    manage_files = [path for path in root.rglob("manage.py") if not any(part in SKIP_DIRS for part in path.parts)]
    if manage_files:
        backend_root = manage_files[0].parent
    else:
        for path in root.rglob("*.py"):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if re.search(r"(?m)^\s*[A-Za-z_]\w*\s*(?::[^=]+)?=\s*FastAPI\s*\(", _read_text(path, 50000)):
                candidates = [parent for parent in [path.parent, *path.parents] if parent == root or root in parent.parents]
                backend_root = next((parent for parent in candidates if (parent / "requirements.txt").exists() or (parent / "pyproject.toml").exists()), root)
                break

    fullstack = bool(frontend_root and backend_root and frontend_root != backend_root)
    return {
        "fullstack": fullstack,
        "frontend_root": str(frontend_root.relative_to(root)).replace("\\", "/") if frontend_root else "",
        "backend_root": str(backend_root.relative_to(root)).replace("\\", "/") if backend_root else "",
        "backend_runtime": _detect_python_runtime(backend_root) if backend_root else {},
    }


def analyze_repository(root: Path) -> dict:
    root = _application_root(root)
    ext_counts = Counter()
    files = []
    total_bytes = 0
    key_files = {}
    dependency_files = ["requirements.txt", "pyproject.toml", "package.json", "pom.xml", "build.gradle", "go.mod", "Cargo.toml"]
    config_candidates = ["Dockerfile", "docker-compose.yml", "docker-compose.yaml", ".env.example", "application.yml", "application.properties", "manage.py", "settings.py", "wsgi.py", "asgi.py"]

    for p in root.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if not p.is_file():
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        files.append(rel)
        total_bytes += p.stat().st_size
        if p.suffix.lower() in LANG_BY_EXT:
            ext_counts[LANG_BY_EXT[p.suffix.lower()]] += 1
        if p.name in dependency_files + config_candidates:
            key_files[rel] = _read_text(p)

    frameworks = []
    deps_text = "\n".join(key_files.values()).lower()
    framework_markers = {
        "FastAPI": ["fastapi"], "Flask": ["flask"], "Django": ["django"],
        "React": ["react"], "Vite": ["vite"], "Next.js": ["next"],
        "Express": ["express"], "Spring Boot": ["spring-boot", "springframework.boot"],
        "ASP.NET": ["microsoft.aspnetcore"], "Gin": ["github.com/gin-gonic/gin"],
    }
    for framework, markers in framework_markers.items():
        if any(m in deps_text for m in markers):
            frameworks.append(framework)

    python_runtime = _detect_python_runtime(root)
    services = _detect_services(root)
    if services["fullstack"]:
        python_runtime = services["backend_runtime"]
    if python_runtime["kind"] == "fastapi" and "FastAPI" not in frameworks:
        frameworks.append("FastAPI")
    if python_runtime["kind"] == "django" and "Django" not in frameworks:
        frameworks.append("Django")

    ports = sorted(set(int(x) for x in re.findall(r"(?:port|PORT)[^0-9]{0,8}(\d{2,5})", deps_text)))[:10]
    dbs = []
    for name, marker in {"PostgreSQL":"postgres", "MySQL":"mysql", "MongoDB":"mongo", "Redis":"redis", "SQLite":"sqlite"}.items():
        if marker in deps_text:
            dbs.append(name)

    primary_language = ext_counts.most_common(1)[0][0] if ext_counts else "Unknown"
    static_web = (root / "index.html").is_file() and not (root / "package.json").is_file()
    if services["fullstack"]:
        app_type = "fullstack-application"
        ports = [8080]
    elif static_web:
        frameworks.append("Static HTML")
        app_type = "static-web-application"
        ports = [8080]
    elif "React" in frameworks or "Vite" in frameworks:
        app_type = "web-application"
    elif "Django" in frameworks:
        app_type = "django-application"
        ports = ports or [8000]
    elif "FastAPI" in frameworks:
        app_type = "fastapi-application"
        ports = ports or [8000]
    elif any(x in frameworks for x in ["Flask", "Express", "Spring Boot", "ASP.NET", "Gin"]):
        app_type = "api-service"
    else:
        app_type = "generic-application"

    api_integrations = _detect_external_apis(root, files, key_files)
    runtime_environment = _detect_runtime_environment(root, files, key_files)
    return {
        "root": str(root),
        "file_count": len(files),
        "total_bytes": total_bytes,
        "languages": dict(ext_counts),
        "primary_language": primary_language,
        "frameworks": frameworks,
        "application_type": app_type,
        "databases": dbs,
        "detected_ports": ports,
        "key_files": list(key_files.keys()),
        "sample_files": files[:80],
        "key_file_contents": key_files,
        "runtime": python_runtime,
        "services": services,
        "database_engine": "mysql" if "MySQL" in dbs else ("postgresql" if "PostgreSQL" in dbs else ("sqlite" if "SQLite" in dbs else "")),
        "api_integrations": api_integrations,
        "runtime_environment": runtime_environment,
    }
