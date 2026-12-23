# IAM design for the current Phase 1 application

Status: DESIGN ONLY. Nothing here has been applied to AWS. This document describes
application permissions inferred from the current Python code; it is not an IAM policy.
Phase A's existing policy is in `security/ec2_role_policy.json` and is not changed here.

## Principles
Use an EC2 instance role or another approved workload identity. Do not put access keys,
secret keys, session tokens, or private keys in source files, `.env`, or Git. Enforce
tenant isolation in application queries and repository methods. Scope every resource ARN
to the exact environment and table/topic where the AWS API supports resource scoping.

## Application permissions

| Component / purpose | DynamoDB or SNS actions | Resource |
|---|---|---|
| Telemetry event ingestion and reads | `dynamodb:PutItem`, `dynamodb:Query` | `TelemetryEvents` |
| Threshold policy read/write | `dynamodb:PutItem`, `dynamodb:GetItem` | `ThresholdPolicies` |
| Banking incident lifecycle, dashboard actions and notification state | `dynamodb:PutItem`, `dynamodb:Query`, `dynamodb:UpdateItem` | `BankingIncidents` |
| Institution selection and lookup | `dynamodb:Scan`, `dynamodb:GetItem` | `BankingInstitutions` |
| Banking notifications | `sns:Publish` | Only the configured BANK_A, BANK_B and BANK_C topics |
| CloudWatch metrics | `cloudwatch:PutMetricData` with `cloudwatch:namespace` condition | `*` (API does not support resource ARNs) |
| CloudWatch application logs | `logs:CreateLogStream`, `logs:PutLogEvents` | Exact application log group and streams |

The dashboard is **not read-only**: alert acknowledgement and resolution update
`BankingIncidents`, and notification delivery updates notification state on the same
incident record. The institutions selector uses `Scan`; institution detail lookup uses
`GetItem`. Do not grant table-wide write access beyond the actions above.

The application does not create tables, change table schemas, create SNS topics, or
manage IAM roles. Human/operator permissions for infrastructure provisioning are separate.

## Configuration
SNS topic ARNs are supplied through `SNS_TOPIC_BANK_A`, `SNS_TOPIC_BANK_B`, and
`SNS_TOPIC_BANK_C` environment variables. The default settings file contains no
account-specific topic ARNs. AWS credentials are obtained from the runtime identity
provider chain; they are never stored in application configuration.

## Team access
Use individual identities and MFA for human access. IAM Identity Center requires AWS
Organizations. Review workload and human permissions independently before deployment.
