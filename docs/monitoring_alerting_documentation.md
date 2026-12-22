# Monitoring, Anomaly Detection, Correlation, and Alerting (Member 4)

## Purpose
Evaluates normalized banking telemetry for `BANK_A` (ABC Bank), `BANK_B` (XYZ Bank), and `BANK_C` (PQR Finance), detects threshold breaches and statistical anomalies, correlates related service issues, manages incident lifecycles, and sends tenant-isolated alerts via AWS SNS.

## Files
- `config/banking_thresholds.json` — Configurable warning/critical thresholds and service overrides.
- `config/alert_schema.json` — Allowed severities (`WARNING`, `CRITICAL`), statuses (`OPEN`, `ACKNOWLEDGED`, `RESOLVED`), and incident fields.
- `processing/threshold_engine.py` — `ThresholdEngine` (Phase B) and `MonitoringEngine` (Phase A compatibility).
- `processing/anomaly_detector.py` — Rolling-window moving average and Z-score anomaly detector.
- `processing/correlation_engine.py` — Banking service dependency correlation within a configurable 5-minute window.
- `processing/severity_classifier.py` — Assigns `WARNING` or `CRITICAL` with escalation for correlated incidents.
- `processing/incident_manager.py` — Generates `INC-001` IDs, deduplicates active incidents, tracks lifecycle, and calls Member 3's repository and Member 4's notifier.
- `notifications/sns_client.py` — Thin SNS wrapper with lazy `boto3` init and exponential backoff retries.
- `notifications/sns_alerts.py` — `SnsNotifier` and `ConsoleNotifier` with tenant routing and 300-second suppression.
- `infrastructure/sns/sns_configuration.md` — SNS topic layout and retry/suppression policy.
- `infrastructure/cloudwatch/alarms.md` — EC2 and custom metric alarm definitions.

## Interfaces
- `ThresholdEngine.evaluate_event(event) -> list[dict]`
- `AnomalyDetector.evaluate_event(event) -> list[dict]`
- `CorrelationEngine.correlate(findings) -> list[dict]`
- `SeverityClassifier.classify_finding(finding, correlated_services=None) -> dict`
- `IncidentManager(repository=None, notifier=None).create_or_update_incident(...) -> dict`
- `SnsNotifier(topic_arns, client=None, max_attempts=3).send(alert) -> dict`

## How to run
From the repository root in PowerShell:

```powershell
python -m unittest discover tests -v
