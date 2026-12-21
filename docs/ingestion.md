
# Telemetry Ingestion

## Purpose

The ingestion component generates synthetic telemetry data for multiple tenants, validates incoming events, normalizes accepted data into the shared event schema, and processes batches of events.

It runs locally and offline without connecting to AWS services.

## Files

- `ingestion/telemetry_generator.py` — Generates synthetic telemetry events for configured tenants, resources, and metrics.
- `ingestion/event_validator.py` — Validates event fields, tenant and resource ownership, metric names, units, metric values, and timestamps.
- `ingestion/normalizer.py` — Converts raw events into the standard event format, handles aliases, converts values and timestamps, and validates the result.
- `ingestion/ingestion_pipeline.py` — Processes telemetry batches and separates accepted and rejected events.
- `tests/test_ingestion.py` — Contains unit tests for the ingestion component.

## Interfaces

The ingestion component provides the following functions:

- `generate_event(tenant_id, resource_id, metric_name, scenario="random")` — Generates one telemetry event.
- `generate_multiple_events(count=10, scenario="random")` — Generates multiple telemetry events.
- `validate_event(event)` — Returns a list of validation errors. An empty list means the event is valid.
- `normalize_event(raw)` — Converts a raw event into the standard event format. Raises `ValueError` if the event is invalid.
- `process_telemetry_batch(count=10, scenario="random")` — Processes a batch and returns accepted and rejected events.

Each normalized event contains exactly seven fields:

1. `event_id`
2. `tenant_id`
3. `resource_id`
4. `metric_name`
5. `metric_value`
6. `unit`
7. `timestamp`

All timestamps are converted to UTC using the shared schema format.

Supported generation scenarios:

- `normal` — Generates values at or below the warning threshold.
- `high` — Generates values above the critical threshold.
- `random` — Generates values across the configured metric range.

## How to run

Run commands from the project root with the virtual environment activated.

Run the ingestion pipeline:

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

## Tests

Run the ingestion tests:

```powershell
python -m unittest tests.test_ingestion -v
```

Run all project tests:

```powershell
python -m unittest discover -s tests -v
```

## Limitations

- Telemetry data is synthetic and is not collected from live EC2 instances.
- No live HTTP ingestion endpoint is implemented.
- This component does not connect to AWS services.
- Events are not persisted to a database by this component.
- Integration with database, alerting, and dashboard components is handled separately.
