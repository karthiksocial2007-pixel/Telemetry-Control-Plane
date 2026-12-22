# Integration guide

How the four members work separately and still fit together.

## 1. File ownership
| Owner | Files |
|---|---|
| Member 1 | `config/`, `security/`, `infrastructure/`, `main.py`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md`, all `__init__.py` (except `dashboard/components/`), `docs/architecture.md`, `banking_requirements.md`, `aws_deployment.md`, `integration_guide.md`, `tests/test_integration.py`, `test_banking_schema.py`, `test_structure.py` |
| Member 2 | `ingestion/*.py` (except `__init__.py`), `tests/test_ingestion.py`, `docs/ingestion.md` |
| Member 3 | `database/*.py`, `reporting/*.py`, `dashboard/`, `tests/test_database.py`, `docs/database.md`, `database_design.md`, `dashboard_documentation.md` |
| Member 4 | `processing/*.py`, `notifications/*.py`, `tests/test_monitoring.py`, `test_processing.py`, `test_notifications.py`, `docs/alerting.md` |

Edit only your own files. Shared contracts change only through a Pull Request that
Member 1 and the affected members approve.

## 2. Branches and merging
| Member | Branch |
|---|---|
| 1 | `feature/architecture-aws` |
| 2 | `feature/banking-ingestion` |
| 3 | `feature/database-dashboard` |
| 4 | `feature/monitoring-alerting` |

Nobody pushes to `main`. Open a Pull Request, have a teammate review, then merge.
Start each branch from the latest `main`. Run `python -m unittest discover -s tests`
before every push. Order: Member 1 foundation first, then Members 2, 3 and 4 in any
order, then Member 1 integration.

## 3. Contracts
Event: `config/event_schema.json`. Incident: `config/alert_schema.json`.
Thresholds: `config/banking_thresholds.json`. Python access: `config/banking_schema.py`.
Timestamps are UTC and fixed width: `2026-12-22T10:30:00.000000Z`.

## 4. Proposed module interfaces (to be confirmed)
Names follow the Phase A style. Owners may adjust them but must tell Member 1 first.
Functions that cross a module boundary should return results rather than raise,
except where noted.

| Module | Proposed interface |
|---|---|
| Member 2 | `generate_banking_events(count, scenario) -> list[event]`; `process_banking_batch(count, scenario) -> {"accepted": [...], "rejected": [{"event", "errors"}]}`; `cloudwatch_publisher.publish(events) -> {"published": int, "error": str or None}` (never raises) |
| Member 4 | `MonitoringEngine.evaluate(event) -> incident dict or None` (shape: `alert_schema.json`); `SnsNotifier.send(incident) -> {"sent", "message_id", "error"}` |
| Member 3 | `TelemetryRepository.save_event(event) -> bool` (False for a duplicate), `get_events(tenant_id, resource_id, start, end, metric_name)`; `AlertRepository.save_incident(incident) -> bool`, `get_incidents(tenant_id, status, start, end)`, `update_status(tenant_id, incident_id, status)`; storage failures raise `StorageError` |

## 5. Moving from Phase A to banking without breaking it
The Phase A modules and their 75 tests are tied to generic tenants and seven-field
events. Until the cut-over they must keep passing. Recommended approach:
1. Add banking support alongside, in the new files or as new functions. Do not change
   the behaviour of existing Phase A functions.
2. Import banking constants from `config.banking_schema`, never from `config.schema`.
3. Write your banking tests in your own test file.
4. At integration Member 1 adds a `--profile phase_a|banking` option to `main.py`.
5. When banking works end to end, the team decides whether to retire Phase A.

Differences that matter:
- Events have an extra field, `service_name`, so eight fields instead of seven.
- `AVAILABILITY` is bad when LOW. Use `classify_value`, not Phase A's `classify`.
- `REQUEST_VOLUME` and `THROUGHPUT` have no static thresholds.
- Phase A `alert_id` becomes `incident_id`. See `phase_a_mapping` in `alert_schema.json`.
- The old `DynamoStore` checks Phase A tenants, so banking events need Member 3's new repository.

## 6. Rules that prevent conflicts
No hard-coded tenants, services or metrics: read them from `config.banking_schema`.
No reading of settings or environment variables outside `main.py` and `config/aws_config.py`.
No credentials anywhere. Tests need no network and no AWS. If something in the
contract is missing or wrong, stop and ask Member 1 instead of working around it.

## 7. Open questions for the team
1. Are the default thresholds acceptable?
2. Is CloudWatch allowed by the mentor, since the original problem statement lists only EC2, DynamoDB, SNS and IAM?
3. Do the proposed interfaces in section 4 suit each owner?
