import json
import re
import secrets
import shutil
import time
from pathlib import Path

import httpx
import yaml

from app.core.config import settings
from app.utils.command import run_command, tool_exists


def _detect_container_port(yaml_text: str) -> int:
    m = re.search(r"containerPort:\s*(\d+)", yaml_text)
    return int(m.group(1)) if m else 8000


def _detect_app_port(run_dir: Path) -> int:
    dockerfile = run_dir / "artifacts" / "Dockerfile.generated"
    if dockerfile.exists():
        m = re.search(r"(?im)^\s*EXPOSE\s+(\d+)", dockerfile.read_text(encoding="utf-8", errors="ignore"))
        if m:
            return int(m.group(1))
    deployment_yaml = (run_dir / "artifacts" / "k8s" / "deployment.yaml").read_text(encoding="utf-8", errors="ignore")
    return _detect_container_port(deployment_yaml)


def docker_build(run_dir: Path, tag: str) -> dict:
    if not tool_exists("docker"):
        return {"ok": False, "detail": "docker not found"}
    res = run_command(["docker", "build", "-t", tag, "."], cwd=run_dir / "deployment_context", timeout=900)
    return {"ok": res["ok"], "detail": res["stderr"] or res["stdout"], "command": res["command"]}


def _load_local_image(run_dir: Path, tag: str) -> dict:
    """Make a host-built image available to common local Kubernetes runtimes."""
    context = run_command(["kubectl", "config", "current-context"], timeout=30)
    current = context["stdout"].strip() if context["ok"] else ""
    if current.startswith("minikube") and tool_exists("minikube"):
        result = run_command(["minikube", "image", "load", tag], timeout=300)
        return {"ok": result["ok"], "runtime": "minikube", "detail": result["stderr"] or result["stdout"]}
    if current.startswith("k3d-") and tool_exists("k3d"):
        cluster = current.removeprefix("k3d-")
        result = run_command(["k3d", "image", "import", tag, "-c", cluster], timeout=300)
        return {"ok": result["ok"], "runtime": "k3d", "detail": result["stderr"] or result["stdout"]}
    if current.startswith("kind-") and tool_exists("kind"):
        cluster = current.removeprefix("kind-")
        result = run_command(["kind", "load", "docker-image", tag, "--name", cluster], timeout=300)
        return {"ok": result["ok"], "runtime": "kind", "detail": result["stderr"] or result["stdout"]}

    nodes = run_command(["kubectl", "get", "nodes", "-o", "jsonpath={.items[*].metadata.name}"], timeout=45)
    node_names = nodes["stdout"].strip().split() if nodes["ok"] else []
    container_nodes = [node for node in node_names if run_command(["docker", "inspect", node], timeout=30)["ok"]]
    if not container_nodes:
        # Classic Docker Desktop shares the host image store with Kubernetes.
        return {"ok": True, "runtime": current or "shared-docker", "detail": "No separate containerized node image store detected; using the host Docker image store"}

    archive = run_dir / f"{run_dir.name}-kubernetes-image.tar"
    saved = run_command(["docker", "image", "save", "-o", str(archive), tag], timeout=300)
    if not saved["ok"]:
        return {"ok": False, "runtime": current, "detail": saved["stderr"] or saved["stdout"]}
    imported = []
    try:
        for node in container_nodes:
            # Stream the archive directly into the node's containerd. Docker
            # Desktop isolation can make a docker-cp path invisible to ctr.
            loaded = run_command(
                ["docker", "exec", "-i", node, "ctr", "--namespace", "k8s.io", "images", "import", "-"],
                timeout=300,
                stdin_path=archive,
            )
            imported.append({"node": node, "ok": loaded["ok"], "detail": loaded["stderr"] or loaded["stdout"]})
            if not loaded["ok"]:
                return {"ok": False, "runtime": current, "detail": loaded["stderr"] or loaded["stdout"], "nodes": imported}
    finally:
        archive.unlink(missing_ok=True)
    return {"ok": True, "runtime": current or "containerd", "detail": f"Imported {tag} into {len(imported)} Kubernetes node image store(s)", "nodes": imported}


def _runtime_secret_values(analysis: dict) -> dict[str, str]:
    values = {"SECRET_KEY": secrets.token_urlsafe(48), "DJANGO_SECRET_KEY": secrets.token_urlsafe(48)}
    common = {
        "ALGORITHM": "HS256", "JWT_ALGORITHM": "HS256", "ACCESS_TOKEN_EXPIRE_MINUTES": "30",
        "DEBUG": "false", "ENVIRONMENT": "production", "APP_ENV": "production",
    }
    for item in analysis.get("runtime_environment", []):
        name = item.get("name", "").upper()
        if not name or name in values:
            continue
        default = str(item.get("default") or "").strip()
        if name == "DATABASE_URL" and not default:
            default = "sqlite:////tmp/cloudforge.db"
        if item.get("sensitive"):
            default = secrets.token_urlsafe(48)
        values[name] = default or common.get(name, "production")
    return values


def _inject_runtime_environment(deployment_file: Path, names: list[str]):
    document = yaml.safe_load(deployment_file.read_text(encoding="utf-8"))
    container = document["spec"]["template"]["spec"]["containers"][0]
    environment = container.setdefault("env", [])
    existing = {entry.get("name") for entry in environment}
    for name in names:
        if name in existing:
            continue
        environment.append({
            "name": name,
            "valueFrom": {"secretKeyRef": {"name": "generated-app-runtime", "key": name}},
        })
    deployment_file.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def deploy_local_k8s(run_dir: Path, tag: str, apply_changes: bool, analysis: dict | None = None) -> dict:
    if not apply_changes:
        return {"ok": True, "applied": False, "detail": "Dry run only. Enable apply_changes to build and deploy."}
    if not (tool_exists("docker") and tool_exists("kubectl")):
        return {"ok": False, "applied": False, "detail": "docker and kubectl are required"}

    cluster = run_command(["kubectl", "cluster-info"], timeout=45)
    if not cluster["ok"]:
        return {
            "ok": False,
            "applied": False,
            "phase": "kubernetes-preflight",
            "detail": "Kubernetes is not reachable. Start Docker Desktop Kubernetes and verify kubectl config current-context.\n" + (cluster["stderr"] or cluster["stdout"]),
        }

    build = docker_build(run_dir, tag)
    if not build["ok"]:
        return {"ok": False, "applied": False, "detail": "Docker build failed", "build": build}

    image_load = _load_local_image(run_dir, tag)
    if not image_load["ok"]:
        return {"ok": False, "applied": False, "phase": "kubernetes-image-load", "detail": "Container image was built but could not be imported into the Kubernetes node.\n" + image_load["detail"], "build": build, "image_load": image_load}

    namespace = settings.kube_namespace
    run_command(["kubectl", "create", "namespace", namespace], timeout=60)
    run_command(["kubectl", "label", "namespace", namespace, "managed-by=llm-cloud-native", "--overwrite"], timeout=60)

    runtime_values = _runtime_secret_values(analysis or {})
    secret_env = run_dir / ".runtime-secret.env"
    secret_manifest = run_dir / ".runtime-secret.yaml"
    try:
        secret_env.write_text("".join(f"{name}={value}\n" for name, value in runtime_values.items()), encoding="utf-8")
        rendered = run_command([
            "kubectl", "create", "secret", "generic", "generated-app-runtime",
            "-n", namespace, f"--from-env-file={secret_env}", "--dry-run=client", "-o", "yaml",
        ], timeout=60)
        if not rendered["ok"]:
            return {"ok": False, "applied": False, "detail": "Unable to generate the Kubernetes runtime secret"}
        secret_manifest.write_text(rendered["stdout"], encoding="utf-8")
        applied_secret = run_command(["kubectl", "apply", "-f", str(secret_manifest)], timeout=60)
        if not applied_secret["ok"]:
            return {"ok": False, "applied": False, "detail": "Unable to apply the Kubernetes runtime secret"}
    finally:
        secret_env.unlink(missing_ok=True)
        secret_manifest.unlink(missing_ok=True)

    deployment_file = run_dir / "artifacts" / "k8s" / "deployment.yaml"
    text = deployment_file.read_text(encoding="utf-8").replace("image: generated-app:latest", f"image: {tag}")
    deployment_file.write_text(text, encoding="utf-8")
    _inject_runtime_environment(deployment_file, list(runtime_values))

    applied = []
    for rel in ["deployment.yaml", "service.yaml"]:
        r = run_command(["kubectl", "apply", "-n", namespace, "-f", str(run_dir / "artifacts" / "k8s" / rel)], timeout=120)
        applied.append(r)
        if not r["ok"]:
            return {"ok": False, "applied": True, "detail": f"kubectl apply failed for {rel}", "steps": applied, "build": build}

    rollout = run_command(["kubectl", "rollout", "status", "deployment/generated-app", "-n", namespace, "--timeout=240s"], timeout=270)
    pods = run_command(["kubectl", "get", "pods", "-n", namespace, "-l", "app=generated-app", "-o", "wide"], timeout=60)
    diagnostics = ""
    if not rollout["ok"]:
        describe = run_command(["kubectl", "describe", "pods", "-n", namespace, "-l", "app=generated-app"], timeout=90)
        events = run_command(["kubectl", "get", "events", "-n", namespace, "--sort-by=.lastTimestamp"], timeout=60)
        logs = run_command(["kubectl", "logs", "-n", namespace, "-l", "app=generated-app", "--all-containers=true", "--tail=300", "--prefix=true"], timeout=90)
        diagnostics = "\n\nPODS\n" + (pods["stdout"] or pods["stderr"])
        diagnostics += "\n\nEVENTS\n" + (events["stdout"] or events["stderr"])
        diagnostics += "\n\nCONTAINER LOGS\n" + (logs["stdout"] or logs["stderr"])
        diagnostics += "\n\nPOD DESCRIPTION\n" + (describe["stdout"] or describe["stderr"])
    return {
        "ok": rollout["ok"], "applied": True, "detail": (rollout["stderr"] or rollout["stdout"]) + diagnostics[-20000:],
        "build": build, "image_load": image_load, "steps": applied, "pods": pods["stdout"] or pods["stderr"],
        "namespace": namespace, "service_name": "generated-app", "service_port": _detect_app_port(run_dir),
        "phase": "kubernetes-rollout",
    }


def aws_terraform_template(app_port: int, database_engine: str = "", api_required: bool = False) -> str:
    template = r'''terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.0" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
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
variable "app_port" {
  type    = number
  default = __APP_PORT__
}
variable "app_archive_path" { type = string }
variable "enable_mysql" {
  type    = bool
  default = __ENABLE_MYSQL__
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_availability_zones" "available" { state = "available" }
data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

resource "aws_vpc" "main" {
  cidr_block           = "10.42.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "cloudforge-vpc" }
}
resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.42.1.0/24"
  map_public_ip_on_launch = true
  tags                    = { Name = "cloudforge-public-subnet" }
}
resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "cloudforge-igw" }
}
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.igw.id
  }
  tags = { Name = "cloudforge-public-rt" }
}
resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}
resource "aws_security_group" "app" {
  name_prefix = "cloudforge-app-"
  description = "CloudForge generated application access"
  vpc_id      = aws_vpc.main.id
  ingress {
    description = "Application HTTP port"
    from_port   = var.app_port
    to_port     = var.app_port
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = { Name = "cloudforge-app-sg" }
}
resource "aws_subnet" "database" {
  count             = var.enable_mysql ? 2 : 0
  vpc_id            = aws_vpc.main.id
  cidr_block        = "10.42.${count.index + 10}.0/24"
  availability_zone = data.aws_availability_zones.available.names[count.index]
  tags              = { Name = "cloudforge-db-${count.index + 1}" }
}
resource "aws_security_group" "database" {
  count       = var.enable_mysql ? 1 : 0
  name_prefix = "cloudforge-db-"
  vpc_id      = aws_vpc.main.id
  ingress {
    from_port       = 3306
    to_port         = 3306
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}
resource "aws_db_subnet_group" "database" {
  count       = var.enable_mysql ? 1 : 0
  name_prefix = "cloudforge-db-"
  subnet_ids  = aws_subnet.database[*].id
}
resource "random_password" "database" {
  count   = var.enable_mysql ? 1 : 0
  length  = 32
  special = false
}
resource "aws_db_instance" "mysql" {
  count                      = var.enable_mysql ? 1 : 0
  identifier_prefix          = "cloudforge-"
  engine                     = "mysql"
  engine_version             = "8.0"
  instance_class             = "db.t3.micro"
  allocated_storage          = 20
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "cloudforge"
  username                   = "cloudforge"
  password                   = random_password.database[0].result
  db_subnet_group_name       = aws_db_subnet_group.database[0].name
  vpc_security_group_ids     = [aws_security_group.database[0].id]
  publicly_accessible        = false
  backup_retention_period    = 1
  skip_final_snapshot        = true
  deletion_protection        = false
  auto_minor_version_upgrade = true
}

resource "aws_s3_bucket" "artifacts" {
  bucket_prefix = "cloudforge-${data.aws_caller_identity.current.account_id}-"
  force_destroy = true
  tags          = { Name = "cloudforge-deployment-artifacts" }
}
resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}
resource "aws_s3_object" "app_zip" {
  bucket = aws_s3_bucket.artifacts.id
  key    = "app-source.zip"
  source = var.app_archive_path
  etag   = filemd5(var.app_archive_path)
}

resource "aws_iam_role" "ec2" {
  name_prefix = "cloudforge-ec2-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}
resource "aws_iam_role_policy" "artifact_read" {
  name = "cloudforge-artifact-read"
  role = aws_iam_role.ec2.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject"]
      Resource = "${aws_s3_bucket.artifacts.arn}/*"
    }]
  })
}
resource "aws_iam_instance_profile" "ec2" {
  name_prefix = "cloudforge-ec2-"
  role        = aws_iam_role.ec2.name
}

resource "aws_instance" "demo" {
  ami                         = data.aws_ami.al2023.id
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.public.id
  vpc_security_group_ids      = [aws_security_group.app.id]
  associate_public_ip_address = true
  iam_instance_profile        = aws_iam_instance_profile.ec2.name

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = 8
  }

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  user_data_replace_on_change = true
  user_data                   = <<-EOF
#!/bin/bash
set -euxo pipefail
exec > >(tee /var/log/cloudforge-bootstrap.log | logger -t cloudforge -s 2>/dev/console) 2>&1
STATUS_FILE=/tmp/deployment-status.txt
echo starting > $STATUS_FILE
upload_status() {
  docker inspect cloudforge-app > /tmp/container-inspect.json 2>&1 || true
  docker logs --timestamps --tail 500 cloudforge-app > /tmp/application.log 2>&1 || true
  aws s3 cp $STATUS_FILE s3://${aws_s3_bucket.artifacts.bucket}/deployment-status.txt --region ${var.aws_region} || true
  aws s3 cp /var/log/cloudforge-bootstrap.log s3://${aws_s3_bucket.artifacts.bucket}/bootstrap.log --region ${var.aws_region} || true
  aws s3 cp /tmp/container-inspect.json s3://${aws_s3_bucket.artifacts.bucket}/container-inspect.json --region ${var.aws_region} || true
  aws s3 cp /tmp/application.log s3://${aws_s3_bucket.artifacts.bucket}/application.log --region ${var.aws_region} || true
}
trap 'code=$?; if [ $code -ne 0 ]; then echo failed > $STATUS_FILE; fi; upload_status' EXIT

dnf install -y docker unzip
command -v curl >/dev/null 2>&1 || dnf install -y curl-minimal
command -v aws >/dev/null 2>&1 || (dnf install -y awscli2 || dnf install -y awscli)
systemctl enable --now docker
mkdir -p /opt/cloudforge/app
for attempt in $(seq 1 12); do
  aws s3 cp s3://${aws_s3_bucket.artifacts.bucket}/${aws_s3_object.app_zip.key} /tmp/app-source.zip --region ${var.aws_region} && break
  sleep 10
done
test -s /tmp/app-source.zip
unzip -o /tmp/app-source.zip -d /opt/cloudforge/app
cd /opt/cloudforge/app
docker build -t cloudforge-generated-app:latest .
docker rm -f cloudforge-app || true
RUNTIME_SECRET=$(cat /proc/sys/kernel/random/uuid | tr -d '-')
DB_HOST='${try(aws_db_instance.mysql[0].address, "")}'
DB_PASSWORD='${try(random_password.database[0].result, "")}'
DB_ENV_ARGS=()
if [ '${var.enable_mysql}' = 'true' ]; then
  DB_ENV_ARGS=(
    -e DB_ENGINE=mysql -e DB_HOST="$DB_HOST" -e DB_PORT=3306 -e DB_NAME=cloudforge -e DB_USER=cloudforge -e DB_PASSWORD="$DB_PASSWORD"
    -e MYSQL_HOST="$DB_HOST" -e MYSQL_PORT=3306 -e MYSQL_DATABASE=cloudforge -e MYSQL_USER=cloudforge -e MYSQL_PASSWORD="$DB_PASSWORD"
    -e DATABASE_URL="mysql://cloudforge:$DB_PASSWORD@$DB_HOST:3306/cloudforge"
  )
fi
docker run -d --restart unless-stopped --name cloudforge-app \
  -p ${var.app_port}:${var.app_port} \
  -e PORT=${var.app_port} \
  -e DJANGO_ALLOWED_HOSTS='*' \
  -e ALLOWED_HOSTS='*' \
  -e DJANGO_SECRET_KEY="$RUNTIME_SECRET" \
  -e SECRET_KEY="$RUNTIME_SECRET" \
  "$${DB_ENV_ARGS[@]}" \
  cloudforge-generated-app:latest
for attempt in $(seq 1 30); do
  test "$(docker inspect -f '{{.State.Running}}' cloudforge-app 2>/dev/null)" = "true" || { docker logs cloudforge-app; exit 1; }
  curl -fsS http://127.0.0.1:${var.app_port}/ >/dev/null && break
  sleep 5
done
curl -fsS http://127.0.0.1:${var.app_port}/ >/dev/null
test "$(docker inspect -f '{{.State.Running}}' cloudforge-app)" = "true"
if [ '__API_REQUIRED__' = 'true' ]; then
  API_OK=false
  for path in /openapi.json /docs /api/openapi.json /api/docs /api/v1/openapi.json /api/v1/docs /api/health /health; do
    if curl -fsS "http://127.0.0.1:${var.app_port}$path" >/dev/null; then API_OK=true; echo "API validation passed: $path"; break; fi
  done
  test "$API_OK" = "true"
fi
if [ '${var.enable_mysql}' = 'true' ]; then
  for attempt in $(seq 1 30); do timeout 3 bash -c "</dev/tcp/$DB_HOST/3306" && break; sleep 5; done
  timeout 3 bash -c "</dev/tcp/$DB_HOST/3306"
  echo "Database TCP connectivity verified"
fi
cat > /usr/local/bin/cloudforge-publish-runtime <<'SCRIPT'
#!/bin/bash
docker inspect cloudforge-app > /tmp/container-inspect.json 2>&1 || true
docker logs --timestamps --tail 1000 cloudforge-app > /tmp/application.log 2>&1 || true
aws s3 cp /tmp/container-inspect.json s3://${aws_s3_bucket.artifacts.bucket}/container-inspect.json --region ${var.aws_region} || true
aws s3 cp /tmp/application.log s3://${aws_s3_bucket.artifacts.bucket}/application.log --region ${var.aws_region} || true
SCRIPT
chmod +x /usr/local/bin/cloudforge-publish-runtime
cat > /etc/systemd/system/cloudforge-runtime-logs.service <<'UNIT'
[Unit]
Description=Publish CloudForge runtime diagnostics
[Service]
Type=oneshot
ExecStart=/usr/local/bin/cloudforge-publish-runtime
UNIT
cat > /etc/systemd/system/cloudforge-runtime-logs.timer <<'UNIT'
[Unit]
Description=Publish CloudForge runtime diagnostics every minute
[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now cloudforge-runtime-logs.timer
/usr/local/bin/cloudforge-publish-runtime
echo ready > $STATUS_FILE
EOF

  depends_on = [aws_s3_object.app_zip, aws_iam_role_policy.artifact_read]
  tags       = { Name = "cloudforge-generated-app" }
}

output "instance_id" { value = aws_instance.demo.id }
output "public_ip" { value = aws_instance.demo.public_ip }
output "application_url" { value = "http://${aws_instance.demo.public_ip}:${var.app_port}" }
output "aws_region" { value = var.aws_region }
output "aws_account_id" { value = data.aws_caller_identity.current.account_id }
output "artifact_bucket" { value = aws_s3_bucket.artifacts.bucket }
output "database_endpoint" { value = try(aws_db_instance.mysql[0].address, null) }
output "ec2_console_url" { value = "https://${var.aws_region}.console.aws.amazon.com/ec2/home?region=${var.aws_region}#InstanceDetails:instanceId=${aws_instance.demo.id}" }
'''
    return template.replace("__APP_PORT__", str(app_port)).replace("__ENABLE_MYSQL__", "true" if database_engine == "mysql" else "false").replace("__API_REQUIRED__", "true" if api_required else "false")


def prepare_aws_terraform(run_dir: Path, analysis: dict | None = None) -> int:
    port = _detect_app_port(run_dir)
    tf_file = run_dir / "artifacts" / "terraform" / "main.tf"
    details = analysis or {}
    api_required = details.get("application_type") in {"fullstack-application", "fastapi-application", "django-application", "api-service"}
    tf_file.write_text(aws_terraform_template(port, details.get("database_engine", ""), api_required), encoding="utf-8")
    return port


def _create_app_archive(run_dir: Path) -> Path:
    archive_base = run_dir / "app-source"
    archive = Path(str(archive_base) + ".zip")
    if archive.exists():
        archive.unlink()
    shutil.make_archive(str(archive_base), "zip", run_dir / "deployment_context")
    return archive.resolve()


def _terraform_outputs(tf: Path, env: dict | None) -> dict:
    out = run_command(["terraform", "output", "-no-color", "-json"], cwd=tf, timeout=60, env=env)
    if not out["ok"]:
        return {}
    try:
        raw = json.loads(out["stdout"])
        return {k: v.get("value") for k, v in raw.items()}
    except Exception:
        return {}


def _verify_ec2(instance_id: str, region: str, env: dict | None) -> dict:
    if not tool_exists("aws") or not instance_id:
        return {"ok": False, "detail": "AWS CLI unavailable or instance ID missing"}
    r = run_command(["aws", "ec2", "describe-instances", "--instance-ids", instance_id, "--region", region, "--output", "json"], timeout=60, env=env)
    if not r["ok"]:
        return {"ok": False, "detail": r["stderr"] or r["stdout"]}
    try:
        data = json.loads(r["stdout"])
        inst = data["Reservations"][0]["Instances"][0]
        return {
            "ok": True, "state": inst.get("State", {}).get("Name"), "instance_id": inst.get("InstanceId"),
            "public_ip": inst.get("PublicIpAddress"), "private_ip": inst.get("PrivateIpAddress"),
            "instance_type": inst.get("InstanceType"), "availability_zone": inst.get("Placement", {}).get("AvailabilityZone"),
        }
    except Exception as e:
        return {"ok": False, "detail": f"Unable to parse EC2 verification: {e}"}


def _wait_for_bootstrap(bucket: str, region: str, env: dict | None, timeout_seconds: int = 480) -> dict:
    if not tool_exists("aws") or not bucket:
        return {"ok": False, "detail": "AWS CLI unavailable or artifact bucket missing"}
    started = time.time()
    last = "Bootstrap status has not been published yet"
    while time.time() - started < timeout_seconds:
        status = run_command(
            ["aws", "s3", "cp", f"s3://{bucket}/deployment-status.txt", "-", "--region", region],
            timeout=30,
            env=env,
        )
        if status["ok"]:
            value = status["stdout"].strip().lower()
            if value == "ready":
                runtime_files = {}
                for key in ["application.log", "container-inspect.json", "bootstrap.log"]:
                    item = run_command(["aws", "s3", "cp", f"s3://{bucket}/{key}", "-", "--region", region], timeout=30, env=env)
                    runtime_files[key] = (item["stdout"] or item["stderr"])[-12000:]
                return {
                    "ok": True,
                    "status": value,
                    "elapsed_seconds": round(time.time() - started, 1),
                    "detail": "EC2 bootstrap built, started, and runtime-validated the application container",
                    "application_log": runtime_files["application.log"],
                    "container_inspect": runtime_files["container-inspect.json"],
                    "bootstrap_log": runtime_files["bootstrap.log"],
                }
            if value == "failed":
                log = run_command(
                    ["aws", "s3", "cp", f"s3://{bucket}/bootstrap.log", "-", "--region", region],
                    timeout=30,
                    env=env,
                )
                detail = (log["stdout"] or log["stderr"] or "EC2 bootstrap failed")[-12000:]
                return {"ok": False, "status": value, "elapsed_seconds": round(time.time() - started, 1), "detail": detail}
            last = f"Bootstrap status: {value or 'empty'}"
        else:
            last = status["stderr"] or status["stdout"] or last
        time.sleep(10)
    return {"ok": False, "status": "timeout", "elapsed_seconds": round(time.time() - started, 1), "detail": last[-2000:]}


def _wait_for_application(url: str, timeout_seconds: int = 360) -> dict:
    if not url:
        return {"ok": False, "detail": "No application URL returned by Terraform"}
    started = time.time()
    attempts = 0
    last = ""
    while time.time() - started < timeout_seconds:
        attempts += 1
        try:
            r = httpx.get(url, timeout=8.0, follow_redirects=True)
            if r.status_code < 500:
                return {"ok": True, "status_code": r.status_code, "attempts": attempts, "elapsed_seconds": round(time.time() - started, 1), "detail": f"Application reachable with HTTP {r.status_code}"}
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = str(e)
        time.sleep(10)
    return {"ok": False, "attempts": attempts, "elapsed_seconds": round(time.time() - started, 1), "detail": f"Application was not reachable before timeout. Last result: {last}"}


def terraform_action(run_dir: Path, apply_changes: bool) -> dict:
    if not tool_exists("terraform"):
        return {"ok": False, "applied": False, "detail": "terraform not found"}

    tf = run_dir / "artifacts" / "terraform"
    app_archive = _create_app_archive(run_dir)
    app_port = _detect_app_port(run_dir)
    env = {"AWS_PROFILE": settings.aws_profile} if settings.aws_profile else None
    common_vars = ["-var", f"aws_region={settings.aws_region}", "-var", f"app_port={app_port}", "-var", f"app_archive_path={app_archive.as_posix()}"]

    init = run_command(["terraform", "init", "-no-color", "-input=false"], cwd=tf, timeout=300, env=env)
    if not init["ok"]:
        return {"ok": False, "applied": False, "detail": init["stderr"] or init["stdout"], "phase": "terraform-init"}

    plan = run_command(["terraform", "plan", "-no-color", "-input=false", "-out=tfplan", *common_vars], cwd=tf, timeout=480, env=env)
    if not plan["ok"] or not apply_changes:
        return {"ok": plan["ok"], "applied": False, "phase": "terraform-plan", "detail": plan["stderr"] or plan["stdout"], "plan": plan, "region": settings.aws_region, "app_port": app_port}

    apply = run_command(["terraform", "apply", "-no-color", "-input=false", "-auto-approve", "tfplan"], cwd=tf, timeout=1200, env=env)
    if not apply["ok"]:
        return {"ok": False, "applied": True, "phase": "terraform-apply", "detail": apply["stderr"] or apply["stdout"], "plan": plan, "apply": apply, "region": settings.aws_region, "app_port": app_port}

    outputs = _terraform_outputs(tf, env)
    instance_id = outputs.get("instance_id", "")
    region = outputs.get("aws_region", settings.aws_region)
    verification = _verify_ec2(instance_id, region, env)
    application_url = outputs.get("application_url", "")
    bootstrap = _wait_for_bootstrap(outputs.get("artifact_bucket", ""), region, env)
    reachability = _wait_for_application(application_url, timeout_seconds=180) if bootstrap.get("ok") else {
        "ok": False,
        "detail": "Public health check skipped because EC2 bootstrap did not complete",
    }

    ok = bool(apply["ok"] and verification.get("ok") and bootstrap.get("ok") and reachability.get("ok"))
    detail_parts = ["Terraform infrastructure apply completed."]
    if instance_id:
        detail_parts.append(f"EC2 instance: {instance_id} in {region}.")
    detail_parts.append(bootstrap.get("detail", "Bootstrap verification not available."))
    detail_parts.append(reachability.get("detail", "Application verification not available."))
    return {
        "ok": ok, "infrastructure_ok": bool(apply["ok"] and verification.get("ok")),
        "application_reachable": bool(reachability.get("ok")), "applied": True,
        "phase": "runtime-verification", "detail": " ".join(detail_parts), "plan": plan, "apply": apply,
        "outputs": outputs, "verification": verification, "bootstrap": bootstrap, "reachability": reachability,
        "instance_id": instance_id, "public_ip": outputs.get("public_ip") or verification.get("public_ip"),
        "url": application_url, "region": region, "account_id": outputs.get("aws_account_id"),
        "artifact_bucket": outputs.get("artifact_bucket"), "ec2_console_url": outputs.get("ec2_console_url"), "app_port": app_port,
        "database_endpoint": outputs.get("database_endpoint"),
        "container_running": bool(bootstrap.get("ok")),
        "api_validated": "API validation passed" in bootstrap.get("bootstrap_log", ""),
        "database_connectivity": ("Database TCP connectivity verified" in bootstrap.get("bootstrap_log", "")) if outputs.get("database_endpoint") else None,
        "application_log": bootstrap.get("application_log", ""),
        "container_inspect": bootstrap.get("container_inspect", ""),
        "bootstrap_log": bootstrap.get("bootstrap_log", ""),
    }
