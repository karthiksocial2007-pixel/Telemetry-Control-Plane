
# Telemetry Ingestion

## Purpose

The ingestion component generates synthetic telemetry for multiple tenants, validates incoming events, normalizes accepted events into the shared schema, and processes telemetry batches.

The project supports two ingestion phases:

- **Phase A:** General multi-tenant infrastructure telemetry.
- **Phase B:** Banking and financial infrastructure telemetry.

Both phases support local execution without requiring an AWS connection. Phase B also provides an optional CloudWatch publisher for sending validated banking telemetry metrics and logs to AWS.

## Files

### Phase A - General Telemetry

- `ingestion/telemetry_generator.py` — Generates synthetic telemetry for configured tenants, resources, and metrics.
- `ingestion/event_validator.py` — Validates event fields, tenant and resource ownership, metric names, units, values, and timestamps.
- `ingestion/normalizer.py` — Converts raw events into the standard event format, handles aliases, converts values and timestamps, and validates the result.
- `ingestion/ingestion_pipeline.py` — Processes general telemetry batches and separates accepted and rejected events.

### Phase B - Banking Telemetry

- `ingestion/banking_event_generator.py` — Generates synthetic banking telemetry for configured banks, services, and metrics.
- `ingestion/banking_ingestion_pipeline.py` — Processes banking telemetry batches using the shared normalizer and validator.
- `ingestion/cloudwatch_publisher.py` — Optionally publishes banking telemetry metrics and operational logs to AWS CloudWatch.

### Tests and Documentation

- `tests/test_ingestion.py` — Contains unit tests for the ingestion component.
- `docs/ingestion.md` — Documents ingestion functionality and interfaces.

## Phase A - General Telemetry

### Interfaces

- `generate_event(tenant_id, resource_id, metric_name, scenario="random")` — Generates one general telemetry event.
- `generate_multiple_events(count=10, scenario="random")` — Generates multiple general telemetry events.
- `validate_event(event)` — Returns a list of validation errors. An empty list means the event is valid.
- `normalize_event(raw)` — Converts a raw event into the standard event format. Raises `ValueError` if the event is invalid.
- `process_telemetry_batch(count=10, scenario="random")` — Processes a telemetry batch and returns accepted and rejected events.

Each normalized Phase A event contains exactly seven fields:

1. `event_id`
2. `tenant_id`
3. `resource_id`
4. `metric_name`
5. `metric_value`
6. `unit`
7. `timestamp`

Timestamps use the shared UTC schema format.

### Generation scenarios

- `normal` — Generates values at or below the warning threshold.
- `high` — Generates values above the critical threshold.
- `random` — Generates values across the configured metric range.

### Run Phase A

```powershell
python -m ingestion.ingestion_pipeline
```

Use the pipeline from Python:

```python
from ingestion.ingestion_pipeline import process_telemetry_batch

result = process_telemetry_batch(10, "random")

print("Accepted:", len(result["accepted"]))
print("Rejected:", len(result["rejected"]))
```

## Phase B - Banking Telemetry

### Banking event structure

Phase B uses the shared banking schema defined by Member 1 in `config/banking_schema.py`.

Each normalized banking event contains exactly eight fields:

1. `event_id`
2. `tenant_id`
3. `resource_id`
4. `service_name`
5. `metric_name`
6. `metric_value`
7. `unit`
8. `timestamp`

The banking event generator uses the shared tenant, service, metric, and threshold definitions. It does not maintain separate hard-coded copies of these definitions.

### Banking interfaces

- `generate_event(tenant_id, resource_id, service_name, metric_name, scenario="random", timestamp=None)` — Generates one banking telemetry event.
- `generate_events(count=10, scenario="random", tenant_id=None, service_name=None)` — Generates multiple banking telemetry events.
- `process_banking_telemetry_batch(count=10, scenario="random", tenant_id=None, service_name=None)` — Generates, normalizes, and validates a banking telemetry batch.

The banking pipeline returns a dictionary containing:

- `accepted` — List of normalized and validated banking events.
- `rejected` — List of rejected events with their validation errors.

### Banking generation scenarios

- `normal` — Generates normal-range metric values.
- `warning` — Generates values in the warning range.
- `critical` — Generates values in the critical range.
- `random` — Generates values across the configured metric range.

### Run Phase B

```powershell
python -m ingestion.banking_ingestion_pipeline
```

Use the banking pipeline from Python:

```python
from ingestion.banking_ingestion_pipeline import (
    process_banking_telemetry_batch
)

result = process_banking_telemetry_batch(
    count=20,
    scenario="random"
)

print("Accepted:", len(result["accepted"]))
print("Rejected:", len(result["rejected"]))
```

## AWS CloudWatch Publishing - Phase B

Phase B provides an optional CloudWatch publisher.

File:

`ingestion/cloudwatch_publisher.py`

Public interface:

```python
publish(events)
```

The function accepts a list of normalized banking telemetry events and returns:

```python
{
    "published": 10,
    "error": None
}
```

- `published` — Number of metric data points successfully submitted to CloudWatch.
- `error` — Error message if publishing fails; otherwise `None`.

The publisher sends:

- Banking telemetry metrics to Amazon CloudWatch Metrics.
- Individual telemetry event records to Amazon CloudWatch Logs.

The publisher handles exceptions and returns an error result instead of raising an exception.

### AWS configuration

AWS settings are loaded through the shared configuration module:

- `config/aws_config.py`
- `config/settings.json`

The default AWS region is `ap-south-1`.

The CloudWatch namespace and log group are read from the shared settings file.

The CloudWatch log group must already exist. The publisher creates its log stream when required.

AWS credentials must be configured outside the source code, using an appropriate AWS credentials profile, environment configuration, or IAM role.

The IAM identity used for publishing needs the following permissions:

- `cloudwatch:PutMetricData`
- `logs:CreateLogStream`
- `logs:PutLogEvents`

### Example: Optional publishing

```python
from ingestion.banking_ingestion_pipeline import (
    process_banking_telemetry_batch
)
from ingestion.cloudwatch_publisher import publish

result = process_banking_telemetry_batch(
    count=10,
    scenario="random"
)

if result["accepted"]:
    publish_result = publish(result["accepted"])

    print("Published:", publish_result["published"])
    print("Publishing error:", publish_result["error"])
```

This example requires valid AWS configuration and credentials. It is not required for local ingestion testing.

## Tests

Run the ingestion tests:

```powershell
python -m unittest tests.test_ingestion -v
```

Run all project tests:

```powershell
python -m unittest discover -s tests -v
```

The ingestion tests include validation, normalization, generation, pipeline, and CloudWatch publisher tests.

CloudWatch publisher tests use mocks and do not require a live AWS connection.

## Limitations

- Telemetry is synthetic; it is not collected directly from live banking infrastructure or EC2 instances.
- No live HTTP ingestion endpoint is implemented.
- Banking CloudWatch publishing is optional and requires AWS configuration, credentials, and permissions.
- The CloudWatch log group must exist before publishing.
- The ingestion component does not persist events to DynamoDB.
- Threshold evaluation, alert generation, database storage, and dashboard integration are handled by their respective project components.
