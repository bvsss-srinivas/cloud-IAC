from pathlib import Path


def _compose_file(analysis: dict, port: int) -> str:
    database = analysis.get("database_engine", "")
    db_block = ""
    dependency = ""
    environment = ""
    if database == "mysql":
        dependency = '''    depends_on:
      database:
        condition: service_healthy
'''
        environment = '''    environment:
      DB_ENGINE: mysql
      DB_HOST: database
      DB_PORT: "3306"
      DB_NAME: cloudforge
      DB_USER: cloudforge
      DB_PASSWORD: ${DB_PASSWORD:-cloudforge-local-change-me}
      DATABASE_URL: mysql://cloudforge:${DB_PASSWORD:-cloudforge-local-change-me}@database:3306/cloudforge
'''
        db_block = '''  database:
    image: mysql:8.4
    restart: unless-stopped
    environment:
      MYSQL_DATABASE: cloudforge
      MYSQL_USER: cloudforge
      MYSQL_PASSWORD: ${DB_PASSWORD:-cloudforge-local-change-me}
      MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD:-cloudforge-root-change-me}
    volumes:
      - mysql-data:/var/lib/mysql
    healthcheck:
      test: ["CMD-SHELL", "mysqladmin ping -h 127.0.0.1 -u root -p$$MYSQL_ROOT_PASSWORD --silent"]
      interval: 10s
      timeout: 5s
      retries: 12
    networks: [cloudforge]
'''
    volumes = "volumes:\n  mysql-data:\n" if database == "mysql" else ""
    return f'''name: cloudforge-generated
services:
  app:
    build:
      context: ../../deployment_context
      dockerfile: Dockerfile
    restart: unless-stopped
    ports:
      - "{port}:{port}"
{environment}{dependency}    networks: [cloudforge]
{db_block}networks:
  cloudforge:
    driver: bridge
{volumes}'''


def write_bundle(repo_root: Path, run_dir: Path, bundle: dict, analysis: dict | None = None) -> list[str]:
    out = run_dir / "artifacts"
    (out / "k8s").mkdir(parents=True, exist_ok=True)
    (out / "terraform").mkdir(parents=True, exist_ok=True)

    files = {
        "Dockerfile.generated": bundle["dockerfile"],
        "k8s/deployment.yaml": bundle["kubernetes_deployment"],
        "k8s/service.yaml": bundle["kubernetes_service"],
        "terraform/main.tf": bundle["terraform_main"],
        ".env.generated.example": bundle["env_example"],
        "RATIONALE.txt": bundle.get("rationale", ""),
        "IMPROVEMENTS.json": __import__("json").dumps(bundle.get("improvements", []), indent=2),
    }
    port = (analysis or {}).get("detected_ports", [8000])
    port = port[0] if port else 8000
    files["compose/docker-compose.generated.yml"] = _compose_file(analysis or {}, int(port))
    if bundle.get("nginx_conf"):
        files["runtime/nginx.conf"] = bundle["nginx_conf"]
    if bundle.get("start_script"):
        files["runtime/start-fullstack.sh"] = bundle["start_script"]
    for rel, content in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    # A deployment copy keeps the source untouched while making Docker build straightforward.
    deploy_ctx = run_dir / "deployment_context"
    if deploy_ctx.exists():
        import shutil
        shutil.rmtree(deploy_ctx)
    import shutil
    shutil.copytree(
        repo_root,
        deploy_ctx,
        ignore=shutil.ignore_patterns(
            ".git", "node_modules", ".venv", "venv", "__pycache__", ".aws",
            ".env", ".env.*", "*.pem", "*.key", "*.tfstate", "*.tfstate.*",
        ),
    )
    shutil.copy2(out / "Dockerfile.generated", deploy_ctx / "Dockerfile")
    if bundle.get("nginx_conf") or bundle.get("start_script"):
        runtime_dir = deploy_ctx / ".cloudforge"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        if bundle.get("nginx_conf"):
            (runtime_dir / "nginx.conf").write_text(bundle["nginx_conf"], encoding="utf-8")
        if bundle.get("start_script"):
            (runtime_dir / "start-fullstack.sh").write_text(bundle["start_script"], encoding="utf-8", newline="\n")

    runtime = (analysis or {}).get("runtime", {})
    settings_module = runtime.get("django_settings_module", "")
    if settings_module:
        settings_path = deploy_ctx / Path(*settings_module.split(".")).with_suffix(".py")
        if settings_path.exists():
            marker = "# CloudForge deployment overrides"
            current = settings_path.read_text(encoding="utf-8", errors="ignore")
            if marker not in current:
                settings_path.write_text(
                    current
                    + f'''\n\n{marker}
import os as _cloudforge_os
from pathlib import Path as _CloudForgePath
_cloudforge_hosts = _cloudforge_os.getenv("DJANGO_ALLOWED_HOSTS", _cloudforge_os.getenv("ALLOWED_HOSTS", "*"))
ALLOWED_HOSTS = [host.strip() for host in _cloudforge_hosts.split(",") if host.strip()]
_cloudforge_base_dir = globals().get("BASE_DIR", _CloudForgePath(__file__).resolve().parent.parent)
STATIC_ROOT = _cloudforge_os.getenv("DJANGO_STATIC_ROOT", str(_cloudforge_base_dir / "staticfiles"))
if _cloudforge_os.getenv("DB_ENGINE") == "mysql":
    import pymysql as _cloudforge_pymysql
    _cloudforge_pymysql.install_as_MySQLdb()
    DATABASES = {{
        "default": {{
            "ENGINE": "django.db.backends.mysql",
            "HOST": _cloudforge_os.environ["DB_HOST"],
            "PORT": _cloudforge_os.getenv("DB_PORT", "3306"),
            "NAME": _cloudforge_os.getenv("DB_NAME", "cloudforge"),
            "USER": _cloudforge_os.getenv("DB_USER", "cloudforge"),
            "PASSWORD": _cloudforge_os.environ["DB_PASSWORD"],
            "CONN_MAX_AGE": 60,
        }}
    }}
''',
                    encoding="utf-8",
                )
    return sorted(files.keys())
