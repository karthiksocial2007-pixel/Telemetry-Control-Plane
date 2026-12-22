# Database Design and Repositories (Member 3)

## Purpose
Stores and retrieves multi-tenant banking telemetry, incidents, threshold policies, and institution metadata for `BANK_A` (ABC Bank), `BANK_B` (XYZ Bank), and `BANK_C` (PQR Finance) using Amazon DynamoDB (with in-memory fallbacks for local testing).

## DynamoDB Table Layout

| Table | Partition Key | Sort Key | Purpose |
| :--- | :--- | :--- | :--- |
| `TelemetryEvents` | `tenant_id` | `timestamp_event_id` | Historical banking service metrics |
| `BankingIncidents` | `tenant_id` | `incident_id` | Incidents detected by Member 4 |
| `ThresholdPolicies` | `tenant_id` | `policy_id` | Dynamic threshold overrides |
| `BankingInstitutions` | `tenant_id` | — | Registered banks and their 5 services |

## Multi-Tenant Isolation
- Every record requires a valid `tenant_id` (`BANK_A`, `BANK_B`, or `BANK_C`).
- All repository reads and updates scope queries by `tenant_id` so one bank can never read or modify another bank's telemetry or incidents.

## Files
- `database/dynamodb_client.py` — Existing Phase A `InMemoryStore` and `DynamoStore` (kept intact).
- `database/telemetry_repository.py` — `TelemetryRepository` (`save_telemetry`, `get_telemetry_by_tenant`, `get_telemetry_by_service`, `get_telemetry_by_time_range`).
- `database/alert_repository.py` — `AlertRepository` (`save_incident`, `get_incidents_by_tenant`, `update_incident_status`).
- `database/institution_repository.py` — `InstitutionRepository` (`save_institution`, `get_all_institutions`, `get_institution`, `get_services`).
- `reporting/health_summary.py` — Existing Phase A health summary and trend functions (kept intact).
- `reporting/trend_analysis.py` — `service_metric_trend` for oldest-first dashboard charts.
- `reporting/incident_reports.py` — `incident_summary` for tenant-scoped severity and status counts.

## How to Run Tests
From the repository root in PowerShell:

```powershell
python -m unittest discover tests -v
