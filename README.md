# Multi-Tenant Banking Infrastructure Monitoring and Autonomous Alerting Platform

A four-member student project (EC2, DynamoDB, SNS, IAM). It started as a generic
telemetry monitoring application (Phase A) and is being adapted to the
**Banking and Finance** industry (Phase B). All data is synthetic. There is no
connection to real banks and no real customer or financial data.

## Problem statement
A bank's payment, transaction, API, authentication and database services emit
separate telemetry. When one service degrades, engineers find out late and trace
the cause by hand. That raises the time to detect and to resolve incidents that
directly affect customers and payments.

## Objectives
1. Ingest and normalize banking telemetry into one common event format.
2. Keep each financial institution's data separate (multi-tenant).
3. Store time-indexed events and incidents in DynamoDB.
4. Detect threshold breaches, recurring failures and related problems.
5. Send automated notifications through SNS.
6. Show institution and service health and incident history.
7. Use least-privilege IAM, structured logging and safe failure handling.

## Proposed solution
A central monitoring platform simulates three institutions, checks their
services against thresholds, correlates related events, raises incidents,
notifies engineers and reports health. The flow is in `docs/architecture.md`.

## Institutions and services monitored (simulated)
Institutions: `BANK_A` ABC Bank, `BANK_B` XYZ Bank, `BANK_C` PQR Finance.

| Service | Main metrics |
|---|---|
| Payment Gateway | response time, failed requests, request volume |
| Transaction Processor | transaction latency, failed transactions, throughput |
| Banking API | response time, request errors, availability |
| Authentication Service | authentication failures, response time, availability |
| Database Service | CPU, memory, connection failures, database latency |

Infrastructure metrics (CPU, memory, network, availability) apply where relevant.
Details: `docs/banking_requirements.md`.

## Technology stack
Python, Boto3, unittest. Planned: Streamlit, Plotly, Pandas (dashboard only).
Git, GitHub, VS Code.

## AWS services
| Service | Status |
|---|---|
| DynamoDB, SNS, IAM, EC2 | Phase A code written and unit-tested with fakes. Not yet run against real AWS resources. |
| CloudWatch (custom metrics, logs, alarms) | Planned for Phase B. Not in the original problem statement, so confirm with the mentor. |

## Project folder structure
`[A]` Phase A, implemented and tested. `[P]` placeholder, owner implements it.
`[F]` Phase B foundation, done.

```
Telemetry-Control-Plane/
|-- main.py                      [A] Phase A end-to-end runner
|-- requirements.txt             [A] Phase A dependencies
|-- .env.example  .gitignore  README.md   [F]
|-- config/
|   |-- schema.py                [A] Phase A contract (generic tenants)
|   |-- logging_setup.py         [A]
|   |-- settings.json            [A] extended with Phase B names
|   |-- banking_schema.py        [F] loads the banking JSON contract
|   |-- event_schema.json        [F] banking event contract
|   |-- alert_schema.json        [F] incident contract
|   |-- banking_thresholds.json  [F] default banking thresholds
|   |-- aws_config.py            [F] settings loader, no AWS calls
|-- ingestion/                   telemetry_generator, event_validator, normalizer,
|                                ingestion_pipeline [A]; banking_event_generator,
|                                cloudwatch_publisher [P]
|-- processing/                  threshold_engine [A]; anomaly_detector,
|                                correlation_engine, severity_classifier [P]
|-- database/                    dynamodb_client [A]; telemetry_repository,
|                                alert_repository, institution_repository [P]
|-- notifications/               sns_alerts [A]; sns_client [P]
|-- reporting/                   health_summary [A]; trend_analysis,
|                                incident_reports [P]
|-- dashboard/                   all [P] (Streamlit app, components, 5 pages)
|-- security/                    README.md [A]; ec2_role_policy.json [A]; iam_design.md [F]
|-- infrastructure/              README placeholders for iam, ec2, cloudwatch, sns [P]
|-- docs/                        see docs/ [A] and [F]
|-- tests/                       Phase A tests [A]; test_banking_schema, test_structure [F];
|                                test_processing, test_notifications [P]
```

## Team responsibilities
| Member | Area | Branch |
|---|---|---|
| 1 | AWS architecture, IAM, security, common config and schemas, integration, deployment docs | `feature/architecture-aws` |
| 2 | Banking telemetry generation, validation, normalization, ingestion, CloudWatch publishing | `feature/banking-ingestion` |
| 3 | DynamoDB repositories, reporting, Streamlit dashboard | `feature/database-dashboard` |
| 4 | Thresholds, anomaly detection, correlation, severity, incidents, SNS, CloudWatch alarms | `feature/monitoring-alerting` |

File-level ownership and rules: `docs/integration_guide.md`.

## Installation and execution (PowerShell)
```
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m unittest discover -s tests
python main.py --backend memory --count 10 --scenario high
```
`main.py` currently runs the Phase A generic flow. A banking mode will be added
at integration. Copy `.env.example` to `.env` if needed and never commit it.
The dashboard has its own `dashboard/requirements.txt`.

## Implementation status
| Item | Status |
|---|---|
| Phase A: generator, validator, normalizer, pipeline | Done, tested |
| Phase A: in-memory and DynamoDB store, threshold engine, SNS notifier, health summary, `main.py` | Done, tested with fakes. Not run on real AWS |
| Phase B foundation: banking schemas, thresholds, config, structure, docs | Done, tested |
| Banking generator, CloudWatch publisher | Planned (Member 2) |
| Anomaly detection, correlation, severity, incidents, CloudWatch alarms | Planned (Member 4) |
| Repositories, reporting, Streamlit dashboard | Planned (Member 3) |
| AWS deployment | Not started |
