# Database and Reporting (Member 3)

Author: Triveni (Member 3) · Branch: `feature/database-reporting`

## Purpose

Stores time-indexed telemetry events and per-tenant threshold policies, reads
event history for a tenant's resource and builds health summaries and metric
trends. Development and tests use `InMemoryStore`, so no AWS access is needed.
`DynamoStore` does the same job against Amazon DynamoDB.

## Files

| File | What it contains |
|---|---|
| `database/dynamodb_client.py` | `InMemoryStore`, `DynamoStore` and shared validation helpers |
| `reporting/health_summary.py` | `health_summary()`, `resource_trend()` and a small demo |
| `tests/test_database.py` | unittest tests, including a fake DynamoDB resource |
| `docs/database.md` | this file |

### Table design

**TelemetryEvents**

| Key | Attribute | Value |
|---|---|---|
| Partition key | `pk` (String) | `tenant_id#resource_id`, e.g. `COMPANY_A#EC2_001` |
| Sort key | `sk` (String) | `timestamp#event_id`, e.g. `2026-12-21T10:30:00.000000Z#EVT_001` |

Each item also holds the seven standard event fields. Because `event_id` is
part of the sort key, two metrics with the same timestamp do not overwrite
each other. Timestamps are fixed-width UTC strings, so sorting the strings
sorts them by time.

**ThresholdPolicies**

| Key | Attribute |
|---|---|
| Partition key | `tenant_id` (String) |
| Sort key | `metric_name` (String) |

Item: `{"tenant_id": "COMPANY_A", "metric_name": "CPU", "warning": 70, "critical": 90}`

### Access patterns

| Need | How |
|---|---|
| Save an event once | `put_item` with `ConditionExpression="attribute_not_exists(pk)"`; a `ConditionalCheckFailedException` means a duplicate and returns `False` |
| History of one resource, oldest first | `Query` on `pk` with `ScanIndexForward=True` (never `Scan`), following `LastEvaluatedKey` |
| History in a time window | `sk BETWEEN start AND end + "#\uffff"`, so the end timestamp is included whatever the `event_id` suffix is (`>=` / `<=` when only one bound is given) |
| One metric only | `FilterExpression` on `metric_name` |
| A tenant's policy for a metric | `get_item` on (`tenant_id`, `metric_name`) |

`DynamoStore` only calls `PutItem`, `GetItem` and `Query`, which are the
three DynamoDB actions the EC2 role is given in `security/` (Member 1).

`start` and `end` must use `TIMESTAMP_FORMAT` (fixed-width UTC, e.g.
`2026-12-21T10:30:00.000000Z`), the same format Member 2's normalizer
produces, because the range is compared as text.

Numbers are converted to `Decimal` when written and back to `int` (whole
numbers) or `float` when read. Any other AWS error is raised as
`config.schema.StorageError`. The boto3 client uses standard retry mode with
3 attempts.

## Interfaces

```python
from database.dynamodb_client import InMemoryStore, DynamoStore
from reporting.health_summary import health_summary, resource_trend

store = InMemoryStore()
# or: DynamoStore(region, events_table, policies_table, resource=None)

store.save_event(event)                      # -> True, or False if duplicate
store.get_events(tenant_id, resource_id, start=None, end=None,
                 metric_name=None)           # -> list of events, oldest first
store.save_policy(tenant_id, metric_name, warning, critical)   # -> None
store.get_policy(tenant_id, metric_name)     # -> {"warning", "critical"} or None

health_summary(store, tenant_id, start=None, end=None)          # -> dict
resource_trend(store, tenant_id, resource_id, metric_name,
               start=None, end=None)          # -> [{"timestamp", "metric_value"}]
```

Rules both stores follow:

- Every method checks the tenant, and the resource belongs to that tenant
  according to `config.schema.RESOURCES`; otherwise `ValueError`. One tenant
  cannot read another tenant's resource.
- `save_event` needs all seven `EVENT_FIELDS` and stores and returns exactly
  those seven. `metric_value` must be a finite number (bool, NaN and
  infinity raise `ValueError`), matching Member 2's validation.
- `get_policy` can be passed straight to Member 4's engine as
  `MonitoringEngine(store.get_policy)`; it returns `None` when no policy is
  saved, so the engine falls back to `DEFAULT_THRESHOLDS`.
- `save_event` returning `False` tells `main.py` (Member 1) not to evaluate or
  notify a duplicate. AWS failures raise `StorageError`, which `main.py`
  catches per event.
- `start` and `end` are inclusive timestamps. `start > end` returns `[]`.
- `save_policy` rejects unknown metrics, non-numbers, negative numbers and
  `warning >= critical` with `ValueError`.

`health_summary` status for a resource is the worst `classify()` result among
the latest value of each metric, using `store.get_policy()` or else
`DEFAULT_THRESHOLDS`. NORMAL becomes `healthy`, WARNING becomes `warning`,
CRITICAL becomes `critical`, and a resource with no events in the window is
`no_data`. `warning_events` and `critical_events` count every event in the
window.

## How to run

From the project root in PowerShell, with the virtual environment active:

```powershell
python -m reporting.health_summary            # demo summary and trend (in memory)
python -m unittest tests.test_database -v     # only my tests
python -m unittest discover -s tests -v       # all tests
```

`DynamoStore` with real AWS is created by `main.py --backend aws` (Member 1),
which reads `config/settings.json` and passes the region and table names in.
`boto3` comes from Member 1's `requirements.txt`; it is imported only when a
`DynamoStore` is created without a `resource`, so the tests do not need it. This module
never reads settings, environment variables or credentials itself.

## Tests

`tests/test_database.py` (41 tests) uses only `unittest`, needs no network
or AWS and writes no files. The same contract tests run against both
`InMemoryStore` and `DynamoStore` with a fake resource object, so the two
behave identically.

| Acceptance test | Covered by |
|---|---|
| Duplicate save returns False and stores one record | `test_save_returns_true_then_false_for_duplicate`, `test_duplicate_uses_conditional_write` |
| One tenant cannot read another tenant's resource | `test_tenant_cannot_read_other_tenants_resource`, `test_other_tenants_data_not_counted` |
| Time-range filter and ordering are correct | `test_time_range_is_inclusive`, `test_results_are_oldest_first`, `test_end_bound_includes_event_id_suffix` |
| Summary counts are correct for hand-made events | `HealthSummaryTests` |
| DynamoStore with a fake resource: Decimal, duplicate, AWS error to StorageError | `DynamoStoreSpecificTests` |

## Limitations

- A duplicate is the same tenant, resource, timestamp and `event_id`. The same
  `event_id` with a different timestamp is stored as a separate event.
- The metric filter is a DynamoDB `FilterExpression`, so read capacity is
  still used for the other metrics in the partition.
- Metrics with no default and no policy are shown in `latest` but are not
  classified.
- `health_summary` reads each resource separately; very long time windows
  mean many reads.
- The DynamoDB tables must be created beforehand (Member 1 / AWS setup); this
  module never creates AWS resources.
