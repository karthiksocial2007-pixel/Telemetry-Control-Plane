# Multi-Tenant Telemetry Correlation and Autonomous Alerting Control Plane

Monitors synthetic infrastructure metrics for several tenants, stores them
in DynamoDB, sends threshold alerts through SNS and prints health summaries.

## Quick start (PowerShell)
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    python main.py --backend memory --count 10 --scenario high

## Documentation
See docs/ for each module and security/README.md for AWS setup.
