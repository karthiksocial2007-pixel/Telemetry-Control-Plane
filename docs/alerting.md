# Alerting and Monitoring (Member 4)

## Purpose
The monitoring and alerting module evaluates normalized telemetry events against tenant-specific or default thresholds, tracks consecutive breaches to flag recurring issues, correlates simultaneous metric breaches on the same tenant resource, and delivers notifications via AWS SNS or console output with retries and duplicate suppression.

## Files
- `processing/threshold_engine.py`: `MonitoringEngine` for threshold evaluation, duplicate `event_id` filtering, recurrence tracking, and 5-minute same-tenant correlation.
- `notifications/sns_alerts.py`: `SnsNotifier` and `ConsoleNotifier` for alert formatting, tenant-isolated SNS topic routing, exponential backoff retries, and 300-second suppression.
- `tests/test_monitoring.py`: Unit tests and acceptance tests using hand-made events and a fake SNS client.
- `docs/alerting.md`: Documentation for this module.

## Interfaces
- `processing.threshold_engine.MonitoringEngine(policy_lookup=None)`
  - `evaluate(event) -> dict | None`
  - Uses `policy_lookup(tenant_id, metric_name)` if provided; falls back to `config.schema.DEFAULT_THRESHOLDS` if it returns `None` or raises an exception.
  - Returns `None` for `NORMAL` readings or repeated `event_id` values.
  - Alert dictionary fields: `alert_id`, `event_id`, `tenant_id`, `resource_id`, `metric_name`, `metric_value`, `threshold`, `severity`, `recurring`, `correlated_metrics`, `timestamp`.
- `notifications.sns_alerts.SnsNotifier(topic_arns, client=None, max_attempts=3)`
  - `send(alert) -> {"sent": bool, "message_id": str | None, "error": str | None}`
  - Publishes strictly to `topic_arns[tenant_id]`; missing topics return an error and never fall back to another tenant.
- `notifications.sns_alerts.ConsoleNotifier()`
  - `send(alert) -> {"sent": bool, "message_id": str | None, "error": str | None}`
  - Prints the same subject and message format and applies the same 300-second suppression.

## How to run
Run the unit and acceptance tests from the project root in PowerShell:

```powershell
python -m unittest discover tests -v
