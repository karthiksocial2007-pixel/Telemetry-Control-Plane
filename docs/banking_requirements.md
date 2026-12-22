# Banking monitoring requirements

Status: requirements for Phase B. Nothing here is implemented yet, except the
contract files in `config/`. All institutions, services and data are simulated.

## Institutions
`BANK_A` ABC Bank, `BANK_B` XYZ Bank, `BANK_C` PQR Finance. A tenant sees only its own data.

## Services, resources and metrics
Resource IDs are `<PREFIX>_<NNN>`: 001 for BANK_A, 002 for BANK_B, 003 for BANK_C
(for example `PAYMENT_001`, `TXN_002`, `DB_003`).

| Service | Prefix | Metrics |
|---|---|---|
| PAYMENT_GATEWAY | PAYMENT | RESPONSE_TIME, FAILED_REQUESTS, REQUEST_VOLUME, AVAILABILITY, CPU, MEMORY, NETWORK |
| TRANSACTION_PROCESSOR | TXN | TRANSACTION_LATENCY, FAILED_TRANSACTIONS, THROUGHPUT, AVAILABILITY, CPU, MEMORY, NETWORK |
| BANKING_API | API | RESPONSE_TIME, REQUEST_ERRORS, AVAILABILITY, CPU, MEMORY, NETWORK |
| AUTHENTICATION_SERVICE | AUTH | AUTH_FAILURES, RESPONSE_TIME, AVAILABILITY, CPU, MEMORY, NETWORK |
| DATABASE_SERVICE | DB | CPU, MEMORY, CONNECTION_FAILURES, DB_LATENCY, NETWORK, AVAILABILITY |

## Units and ranges
| Metric | Unit | Range |
|---|---|---|
| CPU, MEMORY, NETWORK, AVAILABILITY | percentage | 0 to 100 |
| RESPONSE_TIME, TRANSACTION_LATENCY, DB_LATENCY | milliseconds | 0 and up |
| FAILED_REQUESTS, FAILED_TRANSACTIONS, REQUEST_ERRORS, AUTH_FAILURES, CONNECTION_FAILURES | count (whole number) | 0 and up |
| REQUEST_VOLUME | requests_per_minute (whole number) | 0 and up |
| THROUGHPUT | transactions_per_second | 0 and up |

## Default thresholds (assumptions, to be confirmed by the team)
| Metric | Warning | Critical | Direction |
|---|---|---|---|
| CPU | 70 | 90 | higher is worse |
| MEMORY | 75 | 90 | higher is worse |
| NETWORK | 75 | 90 | higher is worse |
| RESPONSE_TIME | 1000 | 2000 | higher is worse |
| FAILED_REQUESTS | 20 | 100 | higher is worse |
| TRANSACTION_LATENCY | 500 | 1500 | higher is worse |
| FAILED_TRANSACTIONS | 10 | 50 | higher is worse |
| REQUEST_ERRORS | 20 | 100 | higher is worse |
| AUTH_FAILURES | 15 | 50 | higher is worse |
| CONNECTION_FAILURES | 5 | 20 | higher is worse |
| DB_LATENCY | 100 | 500 | higher is worse |
| AVAILABILITY | 99.5 | 99.0 | **lower is worse** |
| REQUEST_VOLUME, THROUGHPUT | none | none | anomaly detection only |

The authoritative values are in `config/banking_thresholds.json`.
A value equal to a threshold is not a breach.

## Scenarios the generator should cover (Member 2)
Normal operation, slow payment gateway, transaction failure burst, authentication
failure spike, database connection failures, low availability, and a multi-metric
degradation on one service so correlation can be tested.

## Functional requirements
1. Events follow `config/event_schema.json`, incidents follow `config/alert_schema.json`.
2. Invalid events are rejected with reasons and never reach storage.
3. Duplicate events are ignored.
4. Related breaches on one tenant and service within 5 minutes are correlated.
5. Incidents start OPEN and can become ACKNOWLEDGED and RESOLVED.
6. Notifications go only to the affected tenant's topic.
7. No real customer or financial data, and no credentials in the repository.
