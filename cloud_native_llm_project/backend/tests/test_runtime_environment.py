import tempfile
import unittest
from pathlib import Path

import yaml

from app.services.deployment import _inject_runtime_environment, _runtime_secret_values


class RuntimeEnvironmentTest(unittest.TestCase):
    def test_required_settings_are_generated_and_injected(self):
        analysis = {"runtime_environment": [
            {"name": "DATABASE_URL", "default": "", "sensitive": False},
            {"name": "JWT_SECRET_KEY", "default": "", "sensitive": True},
        ]}
        values = _runtime_secret_values(analysis)
        self.assertEqual(values["DATABASE_URL"], "sqlite:////tmp/cloudforge.db")
        self.assertGreater(len(values["JWT_SECRET_KEY"]), 32)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deployment.yaml"
            path.write_text("""apiVersion: apps/v1
kind: Deployment
spec:
  template:
    spec:
      containers:
        - name: app
          image: generated-app:latest
""", encoding="utf-8")
            _inject_runtime_environment(path, list(values))
            env = yaml.safe_load(path.read_text(encoding="utf-8"))["spec"]["template"]["spec"]["containers"][0]["env"]
            names = {item["name"] for item in env}
            self.assertIn("DATABASE_URL", names)
            self.assertIn("JWT_SECRET_KEY", names)


if __name__ == "__main__":
    unittest.main()
