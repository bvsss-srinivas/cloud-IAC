import shutil
import tempfile
import unittest
from pathlib import Path

from app.services.deployment import aws_terraform_template
from app.services.llm import _template_bundle
from app.utils.command import run_command


class TerraformTemplatesTest(unittest.TestCase):
    def test_aws_bootstrap_avoids_amazon_linux_curl_conflict(self):
        template = aws_terraform_template(8080)
        self.assertNotIn("dnf install -y docker unzip curl", template)
        self.assertIn("dnf install -y docker unzip", template)
        self.assertIn("dnf install -y curl-minimal", template)

    @unittest.skipUnless(shutil.which("terraform"), "Terraform CLI required")
    def test_generated_templates_parse_and_are_formatted(self):
        templates = {
            "fallback": _template_bundle({})["terraform_main"],
            "aws-runtime": aws_terraform_template(8000),
            "aws-custom-port": aws_terraform_template(3000),
            "aws-mysql": aws_terraform_template(8080, "mysql"),
        }
        for name, content in templates.items():
            with self.subTest(template=name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory)
                (path / "main.tf").write_text(content, encoding="utf-8")
                result = run_command(["terraform", "fmt", "-check", "-diff", "-no-color"], cwd=path)
                self.assertTrue(result["ok"], result["stderr"] or result["stdout"])


if __name__ == "__main__":
    unittest.main()
