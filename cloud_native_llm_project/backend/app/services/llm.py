import json
import time
from openai import OpenAI
from app.core.config import settings

SYSTEM_PROMPT = """You are a senior cloud-native DevOps architect. Based only on the supplied repository analysis, generate deployment artifacts. Return STRICT JSON with keys: dockerfile, kubernetes_deployment, kubernetes_service, terraform_main, env_example, rationale, improvements. improvements must be an array of concise objects with title, category, priority, rationale, and action. The artifacts must be conservative, syntactically valid, avoid hard-coded secrets, use non-root containers where reasonable, and include health checks when the app type makes that possible. Terraform should target AWS, but a runtime adapter may normalize it for reliable execution. CRITICAL: the Dockerfile must actually start the detected application, contain CMD or ENTRYPOINT, expose the correct port, and use a production build for React/Vite applications. For FastAPI, use the exact runtime.fastapi_module and runtime.fastapi_object. For Django, run migrations and serve the exact runtime.django_wsgi_module with Gunicorn. Do not invent entrypoints and do not include markdown fences."""


def _usage_metrics(response, purpose: str, latency_ms: float, ok: bool = True, error: str = "", provider: dict | None = None) -> dict:
    usage = getattr(response, "usage", None) if response is not None else None
    input_tokens = getattr(usage, "input_tokens", None) or getattr(usage, "prompt_tokens", 0) or 0
    output_tokens = getattr(usage, "output_tokens", None) or getattr(usage, "completion_tokens", 0) or 0
    total_tokens = getattr(usage, "total_tokens", 0) or input_tokens + output_tokens
    ticks = getattr(usage, "cost_in_usd_ticks", 0) or 0
    provider_cost = round(int(ticks) / 10_000_000_000, 8)
    provider = provider or ({"name": settings.llm_provider, "model": settings.llm_model, "prices": settings.llm_prices})
    input_price, output_price = provider.get("prices", (None, None))
    estimated_cost = round((int(input_tokens) * input_price + int(output_tokens) * output_price) / 1_000_000, 8) if input_price is not None and output_price is not None else 0
    return {
        "purpose": purpose,
        "provider": provider.get("name", "LLM"),
        "model": provider.get("model", ""),
        "ok": ok,
        "latency_ms": round(latency_ms, 2),
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "total_tokens": int(total_tokens),
        "cost_in_usd_ticks": int(ticks),
        "cost_usd": provider_cost or estimated_cost,
        "cost_source": "provider-reported" if provider_cost else ("estimated-from-token-pricing" if estimated_cost else "unavailable"),
        "error": error[:1000],
    }


def _template_bundle(analysis: dict) -> dict:
    lang = analysis.get("primary_language", "Unknown")
    frameworks = analysis.get("frameworks", [])
    port = analysis.get("detected_ports", [8000])[0] if analysis.get("detected_ports") else (3000 if "React" in frameworks else 8000)

    if analysis.get("application_type") == "fullstack-application":
        port = 8080
        services = analysis.get("services", {})
        frontend_root = services.get("frontend_root") or "frontend"
        backend_root = services.get("backend_root") or "backend"
        runtime = services.get("backend_runtime", {})
        backend_requirements = next((name for name in analysis.get("key_files", []) if name.startswith(backend_root + "/") and name.endswith("requirements.txt")), f"{backend_root}/requirements.txt")
        if runtime.get("kind") == "django":
            backend_install = "RUN pip install --no-cache-dir -r /tmp/requirements.txt gunicorn pymysql"
            backend_command = f"python {runtime.get('django_manage_py') or 'manage.py'} migrate --noinput && gunicorn {runtime.get('django_wsgi_module') or 'project.wsgi'}:application --bind 127.0.0.1:8000 --workers 2 --timeout 120"
        else:
            backend_install = "RUN pip install --no-cache-dir -r /tmp/requirements.txt uvicorn"
            backend_command = f"python -m uvicorn {runtime.get('fastapi_module') or 'main'}:{runtime.get('fastapi_object') or 'app'} --host 127.0.0.1 --port 8000 --proxy-headers"
        dockerfile = f'''FROM node:22-alpine AS frontend-build
WORKDIR /frontend
COPY {frontend_root}/package*.json ./
RUN if [ -f package-lock.json ] && npm ci; then :; else rm -rf node_modules package-lock.json && npm install --no-audit --no-fund; fi
COPY {frontend_root}/ .
RUN find . -type f \( -name '*.js' -o -name '*.jsx' -o -name '*.ts' -o -name '*.tsx' \) -exec sed -i -e 's#http://127.0.0.1:8000##g' -e 's#http://localhost:8000##g' {{}} +
ARG VITE_API_URL=/api
ARG VITE_API_BASE_URL=/api
ARG VITE_BACKEND_URL=/api
ENV VITE_API_URL=$VITE_API_URL
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL VITE_BACKEND_URL=$VITE_BACKEND_URL
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
RUN apt-get update && apt-get install -y --no-install-recommends nginx && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY {backend_requirements} /tmp/requirements.txt
{backend_install}
COPY {backend_root}/ .
COPY --from=frontend-build /frontend/dist /usr/share/nginx/html
COPY .cloudforge/nginx.conf /etc/nginx/sites-enabled/default
COPY .cloudforge/start-fullstack.sh /usr/local/bin/start-fullstack
RUN chmod +x /usr/local/bin/start-fullstack && useradd --uid 10001 --create-home appuser && mkdir -p /var/cache/nginx /var/lib/nginx /var/log/nginx /run/nginx && chown -R appuser:appuser /app /usr/share/nginx/html /var/cache/nginx /var/lib/nginx /var/log/nginx /run /usr/local/bin/start-fullstack
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=5 CMD python -c "import socket; a=socket.create_connection(('127.0.0.1',8080),3); a.close(); b=socket.create_connection(('127.0.0.1',8000),3); b.close()" || exit 1
CMD ["/usr/local/bin/start-fullstack"]
'''
        nginx_conf = '''server {
  listen 8080;
  server_name _;
  root /usr/share/nginx/html;
  location = /healthz { access_log off; return 200 "ok\\n"; }
  location /api/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
  location / { try_files $uri $uri/ /index.html; }
}
'''
        start_script = f'''#!/bin/sh
set -eu
cd /app/backend
({backend_command}) &
backend_pid=$!
nginx -g 'daemon off;' &
nginx_pid=$!
shutdown() {{ kill "$backend_pid" "$nginx_pid" 2>/dev/null || true; }}
trap shutdown INT TERM EXIT
while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$nginx_pid" 2>/dev/null; do sleep 2; done
status=0
kill -0 "$backend_pid" 2>/dev/null || wait "$backend_pid" || status=$?
shutdown
wait "$nginx_pid" 2>/dev/null || true
exit "$status"
'''
    elif analysis.get("application_type") == "static-web-application":
        port = 8080
        dockerfile = '''FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY . /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
CMD ["nginx", "-g", "daemon off;"]
'''
    elif lang == "Python":
        runtime = analysis.get("runtime", {})
        key_files = analysis.get("key_files", [])
        requirements = next((name for name in key_files if name.endswith("requirements.txt")), "")
        pyproject = next((name for name in key_files if name.endswith("pyproject.toml")), "")
        if requirements:
            dependency_install = f'''COPY . .
COPY {requirements} /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
'''
        elif pyproject:
            dependency_install = '''COPY . .
RUN pip install --no-cache-dir .
'''
        else:
            dependency_install = ""

        if "Django" in frameworks:
            port = 8000
            manage_py = runtime.get("django_manage_py") or "manage.py"
            wsgi_module = runtime.get("django_wsgi_module") or "project.wsgi"
            dockerfile = f'''FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT={port}
WORKDIR /app
{dependency_install}COPY . .
RUN pip install --no-cache-dir gunicorn && useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=5 CMD python -c "import socket; s=socket.create_connection(('127.0.0.1',{port}),3); s.close()" || exit 1
CMD ["sh", "-c", "python {manage_py} migrate --noinput && gunicorn {wsgi_module}:application --bind 0.0.0.0:{port} --workers 2 --timeout 120"]
'''
        elif "FastAPI" in frameworks:
            port = 8000
            module = runtime.get("fastapi_module") or "main"
            app_object = runtime.get("fastapi_object") or "app"
            extra_install = "RUN pip install --no-cache-dir fastapi uvicorn\n" if not requirements and not pyproject else "RUN pip install --no-cache-dir uvicorn\n"
            dockerfile = f'''FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT={port}
WORKDIR /app
{dependency_install}{extra_install}COPY . .
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=5 CMD python -c "import socket; s=socket.create_connection(('127.0.0.1',{port}),3); s.close()" || exit 1
CMD ["python", "-m", "uvicorn", "{module}:{app_object}", "--host", "0.0.0.0", "--port", "{port}", "--proxy-headers"]
'''
        else:
            dockerfile = f'''FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT={port}
WORKDIR /app
{dependency_install}COPY . .
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE {port}
CMD ["python", "main.py"]
'''
    elif lang in ("JavaScript", "TypeScript"):
        if "React" in frameworks or "Vite" in frameworks:
            port = 8080
            dockerfile = '''FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN if [ -f package-lock.json ] && npm ci; then :; else rm -rf node_modules package-lock.json && npm install --no-audit --no-fund; fi
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
'''
        else:
            dockerfile = f'''FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN if [ -f package-lock.json ] && npm ci --omit=dev; then :; else rm -rf node_modules package-lock.json && npm install --omit=dev --no-audit --no-fund; fi
COPY . .
USER node
EXPOSE {port}
CMD ["npm", "start"]
'''
    elif lang == "Java":
        port = analysis.get("detected_ports", [8080])[0] if analysis.get("detected_ports") else 8080
        keys = analysis.get("key_files", [])
        if any(name.endswith("pom.xml") for name in keys):
            dockerfile = f'''FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /workspace
COPY . .
RUN mvn -B -DskipTests package && find target -maxdepth 1 -type f -name '*.jar' ! -name '*sources*' ! -name '*javadoc*' -exec cp {{}} /app.jar \; -quit && test -s /app.jar

FROM eclipse-temurin:21-jre
RUN useradd --uid 10001 --create-home appuser
WORKDIR /app
COPY --from=build /app.jar /app/app.jar
USER 10001
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 CMD bash -c "</dev/tcp/127.0.0.1/{port}" || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
'''
        elif any(name.endswith(("build.gradle", "build.gradle.kts")) for name in keys):
            dockerfile = f'''FROM gradle:8.10-jdk21 AS build
WORKDIR /workspace
COPY . .
RUN gradle --no-daemon build -x test && find build/libs -maxdepth 1 -type f -name '*.jar' ! -name '*plain*' ! -name '*sources*' -exec cp {{}} /app.jar \; -quit && test -s /app.jar

FROM eclipse-temurin:21-jre
RUN useradd --uid 10001 --create-home appuser
WORKDIR /app
COPY --from=build /app.jar /app/app.jar
USER 10001
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 CMD bash -c "</dev/tcp/127.0.0.1/{port}" || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
'''
        else:
            dockerfile = f'''FROM eclipse-temurin:21-jre
RUN useradd --uid 10001 --create-home appuser
WORKDIR /app
COPY target/*.jar app.jar
USER 10001
EXPOSE {port}
ENTRYPOINT ["java", "-jar", "app.jar"]
'''
    else:
        dockerfile = f'''FROM alpine:3.20\nWORKDIR /app\nCOPY . .\nEXPOSE {port}\nCMD ["sh", "-c", "echo Configure runtime command for detected application && sleep infinity"]\n'''

    deployment = f'''apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: generated-app\nspec:\n  replicas: 1\n  selector:\n    matchLabels:\n      app: generated-app\n  template:\n    metadata:\n      labels:\n        app: generated-app\n    spec:\n      containers:\n        - name: app\n          image: generated-app:latest\n          imagePullPolicy: IfNotPresent\n          ports:\n            - containerPort: {port}\n          resources:\n            requests:\n              cpu: 100m\n              memory: 128Mi\n            limits:\n              cpu: 500m\n              memory: 512Mi\n          readinessProbe:\n            tcpSocket:\n              port: {port}\n            initialDelaySeconds: 5\n            periodSeconds: 10\n          livenessProbe:\n            tcpSocket:\n              port: {port}\n            initialDelaySeconds: 15\n            periodSeconds: 20\n'''
    deployment = deployment.replace(
        "          resources:\n",
        f'''          env:
            - name: PORT
              value: "{port}"
            - name: DJANGO_ALLOWED_HOSTS
              value: "*"
            - name: ALLOWED_HOSTS
              value: "*"
            - name: SECRET_KEY
              valueFrom:
                secretKeyRef:
                  name: generated-app-runtime
                  key: SECRET_KEY
                  optional: true
            - name: DJANGO_SECRET_KEY
              valueFrom:
                secretKeyRef:
                  name: generated-app-runtime
                  key: SECRET_KEY
                  optional: true
          resources:
''',
        1,
    )
    deployment = deployment.replace(
        "    spec:\n      containers:\n",
        '''    spec:
      securityContext:
        runAsNonRoot: true
        seccompProfile:
          type: RuntimeDefault
      containers:
''',
        1,
    ).replace(
        "          ports:\n",
        '''          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: false
            runAsNonRoot: true
            capabilities:
              drop: ["ALL"]
          ports:
''',
        1,
    ).replace(
        "          readinessProbe:\n",
        '''          volumeMounts:
            - name: tmp
              mountPath: /tmp
          readinessProbe:
''',
        1,
    )
    deployment += '''      volumes:
        - name: tmp
          emptyDir: {}
'''
    service = f'''apiVersion: v1\nkind: Service\nmetadata:\n  name: generated-app\nspec:\n  selector:\n    app: generated-app\n  ports:\n    - port: {port}\n      targetPort: {port}\n  type: ClusterIP\n'''
    terraform = r'''terraform {
  required_version = ">= 1.6.0"
  required_providers { aws = { source = "hashicorp/aws", version = "~> 5.0" } }
}

provider "aws" { region = var.aws_region }
variable "aws_region" {
  type    = string
  default = "ap-south-1"
}
variable "instance_type" {
  type    = string
  default = "t3.micro"
}

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
}

resource "aws_vpc" "main" {
  cidr_block = "10.42.0.0/16"
  tags       = { Name = "llm-cloud-native-vpc" }
}
resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.42.1.0/24"
  map_public_ip_on_launch = true
}
resource "aws_internet_gateway" "igw" { vpc_id = aws_vpc.main.id }
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.igw.id
  }
}
resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}
resource "aws_security_group" "app" {
  name   = "llm-generated-app"
  vpc_id = aws_vpc.main.id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
resource "aws_instance" "demo" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.app.id]
  tags                   = { Name = "llm-cloud-native-demo" }
}
output "instance_id" { value = aws_instance.demo.id }
'''
    result = {
        "dockerfile": dockerfile,
        "kubernetes_deployment": deployment,
        "kubernetes_service": service,
        "terraform_main": terraform,
        "env_example": (
            "APP_ENV=production\nPORT=" + str(port) + "\n"
            + ("DJANGO_ALLOWED_HOSTS=*\nDJANGO_DEBUG=False\nDJANGO_SECRET_KEY=replace-me\n" if "Django" in frameworks else "")
        ),
        "rationale": "Template fallback used because an LLM response was unavailable. Configure XAI_API_KEY for Grok-generated artifacts.",
        "improvements": [],
    }
    if analysis.get("application_type") == "fullstack-application":
        result["nginx_conf"] = nginx_conf
        result["start_script"] = start_script
    return result


def _dockerfile_matches_repository(dockerfile: str, analysis: dict) -> bool:
    text = dockerfile.lower()
    has_start = any(line.strip().upper().startswith(("CMD ", "ENTRYPOINT ")) for line in dockerfile.splitlines())
    if not has_start:
        return False
    key_files = {name.rsplit("/", 1)[-1] for name in analysis.get("key_files", [])}
    if analysis.get("application_type") == "static-web-application":
        return "nginx" in text and "npm ci" not in text and "npm start" not in text
    if analysis.get("application_type") == "fullstack-application":
        return "frontend-build" in text and "nginx" in text and ("uvicorn" in text or "gunicorn" in text)
    runtime = analysis.get("runtime", {})
    if "Django" in analysis.get("frameworks", []):
        module = (runtime.get("django_wsgi_module") or "project.wsgi").lower()
        return "gunicorn" in text and module in text and "migrate" in text
    if "FastAPI" in analysis.get("frameworks", []):
        entrypoint = f"{runtime.get('fastapi_module') or 'main'}:{runtime.get('fastapi_object') or 'app'}".lower()
        return ("uvicorn" in text or "gunicorn" in text) and entrypoint in text
    if "npm ci" in text and "package.json" not in key_files:
        return False
    if "pip install" in text and not ({"requirements.txt", "pyproject.toml"} & key_files):
        return False
    return True


def generate_artifacts(analysis: dict, enabled: bool = True) -> tuple[dict, str, list[dict]]:
    providers = settings.llm_providers
    if not enabled or not providers:
        return _template_bundle(analysis), "template-fallback", []
    compact = {k: v for k, v in analysis.items() if k != "key_file_contents"}
    compact["key_file_contents"] = {k: v[:4000] for k, v in analysis.get("key_file_contents", {}).items()}
    metrics = []
    for provider in providers:
      started = time.perf_counter()
      response = None
      try:
        client = OpenAI(api_key=provider["api_key"], base_url=provider["base_url"])
        request = dict(
            model=provider["model"],
            temperature=0.1,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(compact)},
            ],
        )
        if provider["id"] != "anthropic":
            request["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(
            **request,
        )
        data = json.loads(response.choices[0].message.content)
        required = ["dockerfile", "kubernetes_deployment", "kubernetes_service", "terraform_main", "env_example"]
        if not all(data.get(x) for x in required):
            raise ValueError("LLM output missing required artifacts")
        if not _dockerfile_matches_repository(data["dockerfile"], analysis):
            raise ValueError("LLM Dockerfile does not match the detected repository contract")
        metrics.append(_usage_metrics(response, "deployment-artifact-generation", (time.perf_counter() - started) * 1000, provider=provider))
        return data, f"{provider['id']}:{provider['model']}", metrics
      except Exception as e:
        metrics.append(_usage_metrics(response, "deployment-artifact-generation", (time.perf_counter() - started) * 1000, False, str(e), provider))
    bundle = _template_bundle(analysis)
    bundle["rationale"] += " All configured LLM providers failed; deterministic repository-aware templates were used."
    return bundle, "template-fallback-after-provider-chain", metrics


def repair_dockerfile(analysis: dict, dockerfile: str, build_error: str) -> tuple[str | None, dict | None]:
    """Ask the configured LLM for one constrained Dockerfile repair."""
    providers = settings.llm_providers
    if not providers:
        candidate = _template_bundle(analysis)["dockerfile"]
        return (candidate if candidate.strip() != dockerfile.strip() else None), None
    prompt = {
        "repository_analysis": {k: v for k, v in analysis.items() if k != "root"},
        "current_dockerfile": dockerfile,
        "docker_build_error": build_error[-12000:],
        "requirements": [
            "Return JSON with exactly one key named dockerfile",
            "Correct only the build/runtime problem supported by the error",
            "Preserve the detected entrypoint and port",
            "Do not include markdown fences or secrets",
            "Use a non-root runtime user",
        ],
    }
    last_metric = None
    for provider in providers:
      started = time.perf_counter()
      response = None
      try:
        client = OpenAI(api_key=provider["api_key"], base_url=provider["base_url"])
        request = dict(
            model=provider["model"], temperature=0,
            messages=[{"role": "system", "content": "Repair the Dockerfile using only the supplied repository facts and build error."}, {"role": "user", "content": json.dumps(prompt)}],
        )
        if provider["id"] != "anthropic": request["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(
            **request,
        )
        candidate = json.loads(response.choices[0].message.content).get("dockerfile", "")
        metric = _usage_metrics(response, "dockerfile-build-repair", (time.perf_counter() - started) * 1000, provider=provider)
        return (candidate if candidate and _dockerfile_matches_repository(candidate, analysis) else None), metric
      except Exception as e:
        last_metric = _usage_metrics(response, "dockerfile-build-repair", (time.perf_counter() - started) * 1000, False, str(e), provider)
    return None, last_metric


def suggest_improvements(analysis: dict, checks: list[dict], deployment: dict) -> tuple[list[dict], dict | None]:
    providers = settings.llm_providers
    if not providers:
        return _fallback_improvements(analysis, checks), None
    compact_checks = [{"name": c.get("name"), "ok": c.get("ok"), "findings": c.get("findings"), "detail": c.get("detail", "")[-1500:]} for c in checks]
    prompt = {
        "repository": {k: v for k, v in analysis.items() if k not in {"root", "key_file_contents"}},
        "validation_and_security": compact_checks,
        "deployment": {k: v for k, v in deployment.items() if k not in {"plan", "apply", "container_inspect", "bootstrap_log", "application_log"}},
    }
    last_metric = None
    for provider in providers:
      started = time.perf_counter()
      response = None
      try:
        client = OpenAI(api_key=provider["api_key"], base_url=provider["base_url"])
        request = dict(model=provider["model"], temperature=0.2, messages=[{"role": "system", "content": "Review this analyzed and deployed project. Return strict JSON with an improvements array. Each item must have title, category, priority (high/medium/low), rationale, and action. Prioritize security, reliability, performance, cost, maintainability, and developer experience. Do not invent repository facts."}, {"role": "user", "content": json.dumps(prompt)}])
        if provider["id"] != "anthropic": request["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(
            **request,
        )
        items = json.loads(response.choices[0].message.content).get("improvements", [])
        items = [item for item in items if isinstance(item, dict)][:12]
        return items, _usage_metrics(response, "post-deployment-improvement-analysis", (time.perf_counter() - started) * 1000, provider=provider)
      except Exception as e:
        last_metric = _usage_metrics(response, "post-deployment-improvement-analysis", (time.perf_counter() - started) * 1000, False, str(e), provider)
    return _fallback_improvements(analysis, checks), last_metric


def _fallback_improvements(analysis: dict, checks: list[dict]) -> list[dict]:
    """Useful, repository-grounded advice when Grok is unavailable."""
    items = []
    if not analysis.get("databases"):
        items.append({"title": "Define production state strategy", "category": "Reliability", "priority": "medium", "rationale": "No external database dependency was detected in the analyzed manifests.", "action": "Confirm whether the service is intentionally stateless; otherwise declare a managed database and backup policy."})
    if analysis.get("application_type") in {"api-service", "fastapi-application", "django-application", "fullstack-application"}:
        items.append({"title": "Publish an application health contract", "category": "Operations", "priority": "high", "rationale": "API workloads need explicit startup, readiness and dependency health signals.", "action": "Expose /healthz and /readyz endpoints and use them in Kubernetes probes and deployment validation."})
    if any(not check.get("ok") for check in checks):
        items.append({"title": "Resolve flagged validation findings", "category": "Security", "priority": "high", "rationale": "One or more build, IaC or security checks reported findings.", "action": "Open Validation & Security, review each failed card, and remediate blocking findings before production promotion."})
    items.append({"title": "Add deployment-level observability", "category": "Performance", "priority": "medium", "rationale": "Request latency, error rate and saturation should be tracked beyond a one-time deployment benchmark.", "action": "Export structured logs and RED metrics, then alert on p95 latency and error-budget burn."})
    return items[:6]
