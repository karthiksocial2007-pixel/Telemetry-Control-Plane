# Architecture

## Purpose
Describes how the platform works. Phase A is implemented. Phase B is planned.

## Phase A: implemented (generic tenants)
Flow: generate -> normalize and validate -> save -> evaluate -> notify -> report.
Duplicates are skipped before evaluation. One failed event does not stop a batch.
`main.py` connects the modules. Phase A uses `config/schema.py` and tenants
`COMPANY_A`, `COMPANY_B` and `COMPANY_C`.

Run:

    python main.py --backend memory --count 10 --scenario high
    python main.py --backend aws --count 10 --scenario high

The aws backend needs `SNS_TOPIC_COMPANY_A`, `_B` and `_C`.

Limits: telemetry is synthetic. Engine state and alert suppression are lost on
restart. There is no live ingestion endpoint. It has not been run against real AWS.

## Phase B: planned (banking)
```
Synthetic banking services (BANK_A/B/C x 5 services)
        |  ingestion/banking_event_generator.py        Member 2
        v
Validate and normalize (event_schema.json)             Member 2
        |-----------------------------> CloudWatch custom metrics and logs   Member 2
        v
Processing: thresholds, anomalies, correlation,        Member 4
severity -> incident (alert_schema.json)
        |                          |
        v                          v
Repositories (DynamoDB)        SNS notification         Member 3 / Member 4
telemetry, incidents
        |
        v
Reporting and Streamlit dashboard                       Member 3
```
CloudWatch does not copy metrics into DynamoDB. Each arrow is an explicit Python
call between modules. Proposed signatures are in `docs/integration_guide.md`.

## Shared contracts (Phase B)
| File | Defines |
|---|---|
| `config/event_schema.json` | event fields, institutions, services, metrics, resources |
| `config/alert_schema.json` | incident fields, severities, statuses |
| `config/banking_thresholds.json` | default thresholds and direction |
| `config/banking_schema.py` | loads the above and offers helpers such as `classify_value` |

## Multi-tenancy
Every record carries `tenant_id`. A resource belongs to one tenant, and the
DynamoDB key is `tenant_id#resource_id`. Every function that reads or writes must
check ownership. IAM alone does not isolate tenants.

## Security
Least-privilege roles, no credentials in code or Git, structured JSON logs.
See `security/iam_design.md`.
