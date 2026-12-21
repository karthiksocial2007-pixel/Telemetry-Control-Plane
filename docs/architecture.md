# Architecture

## Purpose
Connects ingestion, storage, alerting and reporting.
Flow: generate -> normalize and validate -> save -> evaluate -> notify -> report.
Duplicates are skipped before evaluation.

## Files
main.py, config/, ingestion/, database/, processing/, notifications/, reporting/

## Interfaces
main.py creates a store and notifier, then passes accepted events to the
store, the MonitoringEngine and the notifier.

## How to run
    python main.py --backend memory --count 10 --scenario high
    python main.py --backend aws --count 10 --scenario high
The aws backend needs SNS_TOPIC_COMPANY_A, _B and _C.

## Tests
    python -m unittest discover -s tests -v

## Limitations
Telemetry is synthetic. Engine state and alert suppression are lost on
restart. There is no live ingestion endpoint or dashboard.
