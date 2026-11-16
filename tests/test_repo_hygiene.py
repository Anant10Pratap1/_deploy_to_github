"""
Stage 2 / Batch E: repository and deployment files (Stage 1 findings H1, H5, H6, no CI).

These assert what the files say; they cannot prove that Render or Docker behave
accordingly - that is what the CI `docker` job and a real deploy are for.
"""
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class IgnoreFiles(unittest.TestCase):
    def test_gitignore_keeps_secrets_and_runtime_state_out(self):
        text = read(".gitignore")
        for entry in (".env", ".env.*", "*.db", "*.db-wal", "*.db-shm", "ml_data/charts/",
                      "_public_log.txt", "backups/"):
            self.assertIn(entry, text.splitlines(), entry)
        self.assertIn("!.env.example", text.splitlines())

    def test_dockerignore_keeps_them_out_of_the_image(self):
        lines = read(".dockerignore").splitlines()
        for entry in (".env", ".env.*", "*.db", "ml_data/charts/", ".git/"):
            self.assertIn(entry, lines, entry)

    @unittest.skipUnless(shutil.which("git") and os.path.isdir(os.path.join(ROOT, ".git")), "not a git checkout")
    def test_no_runtime_state_is_tracked(self):
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        bad = [f for f in files if re.search(r"\.(db|sqlite3?)$", f) or f == ".env"
               or f.startswith(("ml_data/charts/", "ml_data/ml/"))]
        self.assertEqual(bad, [])


class DeployFiles(unittest.TestCase):
    def test_render_blueprint_is_public_and_points_at_a_data_path(self):
        text = read("render.yaml")
        self.assertRegex(text, r'key: PUBLIC_DEPLOYMENT\s+value: "true"')
        self.assertIn("DATABASE_PATH", text)
        self.assertIn("healthCheckPath: /api/health", text)
        for secret in ("GEMINI_API_KEY", "ADMIN_TOKEN", "SD_SECRET_KEY"):
            self.assertRegex(text, rf"key: {secret}\s+sync: false")

    def test_persistent_blueprint_declares_a_disk_under_the_database_path(self):
        text = read("render.persistent.example.yaml")
        self.assertRegex(text, r"mountPath: /data")
        self.assertIn("DATABASE_PATH", text)
        self.assertIn("/data/sanatan_drishti.db", text)
        self.assertNotRegex(text, r"plan:\s*free")

    def test_dockerfile_does_not_trust_proxy_headers_blindly(self):
        text = read("Dockerfile")
        self.assertIn("--no-proxy-headers", text)
        self.assertIn("HEALTHCHECK", text)
        self.assertNotIn("--reload", text)

    def test_ci_runs_the_suite_and_never_deploys_or_uses_secrets(self):
        text = read(".github/workflows/ci.yml")
        self.assertIn("tests/run_all_tests.py", text)
        self.assertIn("docker build", text)
        self.assertNotRegex(text, r"secrets\.")
        self.assertNotRegex(text, r"(?i)render.*deploy|deploy-hook|trigger_deploy")

    def test_env_example_has_no_real_looking_credentials(self):
        text = read(".env.example")
        for pattern in (r"AIza[0-9A-Za-z_\-]{35}", r"sk-[A-Za-z0-9]{20,}", r"sd_live_[A-Za-z0-9_\-]{30,}"):
            self.assertIsNone(re.search(pattern, text), pattern)


if __name__ == "__main__":
    unittest.main()
