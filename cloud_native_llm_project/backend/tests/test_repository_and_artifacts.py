import tempfile
import unittest
from pathlib import Path

from app.services.llm import _dockerfile_matches_repository, _template_bundle
from app.services.repository import analyze_repository
from app.services.artifacts import write_bundle


class RepositoryAndArtifactsTest(unittest.TestCase):
    def test_static_site_inside_repository_wrapper_uses_nginx(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            root = workspace / "source"
            root.mkdir()
            (root / ".git").mkdir()
            app = root / "Dice_Game_2P"
            app.mkdir()
            (app / "index.html").write_text("<script src='script.js'></script>", encoding="utf-8")
            (app / "script.js").write_text("console.log('ready')", encoding="utf-8")

            analysis = analyze_repository(root)
            bundle = _template_bundle(analysis)

            self.assertEqual(analysis["application_type"], "static-web-application")
            self.assertEqual(Path(analysis["root"]), app)
            self.assertEqual(analysis["detected_ports"], [8080])
            self.assertIn("nginx", bundle["dockerfile"].lower())
            self.assertNotIn("npm ci", bundle["dockerfile"].lower())
            self.assertTrue(_dockerfile_matches_repository(bundle["dockerfile"], analysis))

    def test_rejects_npm_dockerfile_without_package_manifest(self):
        analysis = {
            "application_type": "generic-application",
            "key_files": [],
        }
        invalid = 'FROM node:22-alpine\nRUN npm ci\nCMD ["npm", "start"]\n'
        self.assertFalse(_dockerfile_matches_repository(invalid, analysis))

    def test_nested_fastapi_entrypoint_is_detected_and_generated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
            (root / "app").mkdir()
            (root / "app" / "__init__.py").write_text("", encoding="utf-8")
            (root / "app" / "main.py").write_text(
                "from fastapi import FastAPI\napi = FastAPI()\n",
                encoding="utf-8",
            )
            analysis = analyze_repository(root)
            bundle = _template_bundle(analysis)
            self.assertEqual(analysis["application_type"], "fastapi-application")
            self.assertEqual(analysis["runtime"]["fastapi_module"], "app.main")
            self.assertEqual(analysis["runtime"]["fastapi_object"], "api")
            self.assertIn("app.main:api", bundle["dockerfile"])
            self.assertTrue(_dockerfile_matches_repository(bundle["dockerfile"], analysis))

    def test_django_runtime_and_deployment_override_are_generated(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            root = workspace / "source"
            root.mkdir()
            (root / "requirements.txt").write_text("Django==5.1\n", encoding="utf-8")
            (root / "manage.py").write_text("# django management\n", encoding="utf-8")
            project = root / "mysite"
            project.mkdir()
            (project / "__init__.py").write_text("", encoding="utf-8")
            (project / "settings.py").write_text("from pathlib import Path\nBASE_DIR=Path(__file__).resolve().parent.parent\nSECRET_KEY='test'\nALLOWED_HOSTS=[]\n", encoding="utf-8")
            (project / "wsgi.py").write_text(
                "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')\n",
                encoding="utf-8",
            )
            analysis = analyze_repository(root)
            bundle = _template_bundle(analysis)
            self.assertEqual(analysis["application_type"], "django-application")
            self.assertEqual(analysis["runtime"]["django_wsgi_module"], "mysite.wsgi")
            self.assertIn("gunicorn mysite.wsgi:application", bundle["dockerfile"])
            self.assertIn("manage.py migrate", bundle["dockerfile"])
            self.assertTrue(_dockerfile_matches_repository(bundle["dockerfile"], analysis))

            run_dir = workspace / "run"
            write_bundle(root, run_dir, bundle, analysis)
            compose = (run_dir / "artifacts" / "compose" / "docker-compose.generated.yml").read_text(encoding="utf-8")
            self.assertIn("services:", compose)
            patched = (run_dir / "deployment_context" / "mysite" / "settings.py").read_text(encoding="utf-8")
            self.assertIn("CloudForge deployment overrides", patched)
            self.assertIn("DJANGO_ALLOWED_HOSTS", patched)

    def test_fullstack_react_django_mysql_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "frontend").mkdir()
            (root / "frontend" / "package.json").write_text('{"dependencies":{"react":"latest"},"devDependencies":{"vite":"latest"}}', encoding="utf-8")
            (root / "backend" / "site").mkdir(parents=True)
            (root / "backend" / "requirements.txt").write_text("Django\nPyMySQL\n", encoding="utf-8")
            (root / "backend" / "manage.py").write_text("# manage\n", encoding="utf-8")
            (root / "backend" / "site" / "wsgi.py").write_text("import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'site.settings')\n", encoding="utf-8")
            (root / "backend" / "site" / "settings.py").write_text("DATABASES={'default':{'ENGINE':'django.db.backends.mysql'}}\n", encoding="utf-8")
            analysis = analyze_repository(root)
            bundle = _template_bundle(analysis)
            self.assertEqual(analysis["application_type"], "fullstack-application")
            self.assertEqual(analysis["database_engine"], "mysql")
            self.assertIn("frontend-build", bundle["dockerfile"])
            self.assertIn("rm -rf node_modules package-lock.json", bundle["dockerfile"])
            self.assertIn("gunicorn site.wsgi:application", bundle["start_script"])
            self.assertIn("proxy_pass", bundle["nginx_conf"])
            with tempfile.TemporaryDirectory() as output:
                run_dir = Path(output)
                write_bundle(root, run_dir, bundle, analysis)
                compose = (run_dir / "artifacts" / "compose" / "docker-compose.generated.yml").read_text(encoding="utf-8")
                self.assertIn("mysql:8.4", compose)
                self.assertIn("condition: service_healthy", compose)

    def test_react_build_recovers_from_an_inconsistent_lockfile(self):
        analysis = {
            "application_type": "generic-application",
            "primary_language": "JavaScript",
            "frameworks": ["React", "Vite"],
            "detected_ports": [3000],
            "key_files": ["package.json", "package-lock.json"],
        }
        dockerfile = _template_bundle(analysis)["dockerfile"]
        self.assertIn("[ -f package-lock.json ] && npm ci", dockerfile)
        self.assertIn("rm -rf node_modules package-lock.json", dockerfile)
        self.assertIn("npm install --no-audit --no-fund", dockerfile)

    def test_external_api_inventory_detects_key_names_without_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements.txt").write_text("fastapi\nstripe\n", encoding="utf-8")
            (root / "main.py").write_text(
                "import os, stripe\nstripe.api_key = os.getenv('STRIPE_SECRET_KEY')\n",
                encoding="utf-8",
            )
            analysis = analyze_repository(root)
            providers = {item["provider"] for item in analysis["api_integrations"]}
            self.assertIn("Stripe", providers)
            self.assertNotIn("secret", str(analysis["api_integrations"]).lower().replace("stripe secret/publishable key", ""))

    def test_required_pydantic_settings_are_detected_without_secret_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements.txt").write_text("fastapi\npydantic-settings\n", encoding="utf-8")
            (root / "config.py").write_text(
                "from pydantic_settings import BaseSettings\n"
                "class Settings(BaseSettings):\n"
                "    database_url: str\n"
                "    jwt_secret_key: str\n"
                "    algorithm: str = 'HS256'\n",
                encoding="utf-8",
            )
            analysis = analyze_repository(root)
            environment = {item["name"]: item for item in analysis["runtime_environment"]}
            self.assertIn("DATABASE_URL", environment)
            self.assertIn("JWT_SECRET_KEY", environment)
            self.assertTrue(environment["JWT_SECRET_KEY"]["sensitive"])
            self.assertEqual(environment["JWT_SECRET_KEY"]["default"], "")


if __name__ == "__main__":
    unittest.main()
