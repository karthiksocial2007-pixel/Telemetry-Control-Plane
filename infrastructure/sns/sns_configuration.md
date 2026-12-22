# Amazon SNS Configuration (Member 4)

## Topics
One isolated SNS topic per simulated banking institution:
- `banking-bank-a` — BANK_A (ABC Bank) notifications
- `banking-bank-b` — BANK_B (XYZ Bank) notifications
- `banking-bank-c` — BANK_C (PQR Finance) notifications

## Environment Variables
Supplied by `main.py` when running with AWS SNS enabled:
- `SNS_TOPIC_COMPANY_A` / `SNS_TOPIC_BANK_A`
- `SNS_TOPIC_COMPANY_B` / `SNS_TOPIC_BANK_B`
- `SNS_TOPIC_COMPANY_C` / `SNS_TOPIC_BANK_C`

## Subscriptions
- Create email subscriptions for each tenant's operations contact.
- Confirm each email subscription before notifications become active.
- Never fall back to another tenant's topic if an ARN is missing.

## Retry & Suppression Policy
- Retries failed `publish` calls up to `max_attempts` (default `3`) with exponential backoff.
- Suppresses duplicate alerts for the same tenant/service/incident/severity for 300 seconds after a successful send.
