"""Checks the project structure and that no credentials are committed (Member 1)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXPECTED_FILES = """
ingestion/__init__.py ingestion/telemetry_generator.py ingestion/banking_event_generator.py
ingestion/event_validator.py ingestion/normalizer.py ingestion/ingestion_pipeline.py
ingestion/cloudwatch_publisher.py
processing/__init__.py processing/threshold_engine.py processing/anomaly_detector.py
processing/correlation_engine.py processing/severity_classifier.py
database/__init__.py database/dynamodb_client.py database/telemetry_repository.py
database/alert_repository.py database/institution_repository.py
notifications/__init__.py notifications/sns_client.py notifications/sns_alerts.py
reporting/__init__.py reporting/health_summary.py reporting/trend_analysis.py
reporting/incident_reports.py
dashboard/app.py dashboard/requirements.txt dashboard/components/sidebar.py
dashboard/components/metric_cards.py dashboard/components/charts.py
dashboard/components/alert_table.py dashboard/pages/1_Institution_Monitoring.py
dashboard/pages/2_Transaction_Monitoring.py dashboard/pages/3_Infrastructure_Monitoring.py
dashboard/pages/4_Alert_Management.py dashboard/pages/5_Historical_Reports.py
security/README.md security/iam_design.md
config/settings.json config/event_schema.json config/banking_thresholds.json
config/aws_config.py config/alert_schema.json config/banking_schema.py config/schema.py
infrastructure/README.md infrastructure/iam/README.md infrastructure/ec2/README.md
infrastructure/cloudwatch/README.md infrastructure/sns/README.md
docs/architecture.md docs/banking_requirements.md docs/database_design.md
docs/dashboard_documentation.md docs/aws_deployment.md docs/integration_guide.md
tests/test_ingestion.py tests/test_processing.py tests/test_database.py
tests/test_notifications.py tests/test_integration.py
main.py requirements.txt .env.example .gitignore README.md
""".split()

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"aws_secret_access_key\s*=\s*\S+", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


class StructureTests(unittest.TestCase):
    def test_expected_files_exist(self):
        missing = [p for p in EXPECTED_FILES if not os.path.isfile(os.path.join(ROOT, p))]
        self.assertEqual(missing, [])

    def test_python_packages_have_init(self):
        for folder in ("config", "ingestion", "processing", "database",
                       "notifications", "reporting", "tests", "dashboard/components"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, folder, "__init__.py")), folder)

    def test_gitignore_has_required_entries(self):
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as file:
            lines = {line.strip() for line in file}
        for entry in (".env", ".venv/", "venv/", "__pycache__/", "*.pyc",
                      ".pytest_cache/", ".streamlit/secrets.toml"):
            self.assertIn(entry, lines)

    def test_no_credentials_in_files(self):
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                if name == "test_structure.py":
                    continue
                path = os.path.join(folder, name)
                try:
                    with open(path, encoding="utf-8") as file:
                        text = file.read()
                except (UnicodeDecodeError, OSError):
                    continue
                for pattern in SECRET_PATTERNS:
                    self.assertIsNone(pattern.search(text), path)


if __name__ == "__main__":
    unittest.main()
