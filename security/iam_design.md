# IAM design for Phase B

Status: DESIGN ONLY. Nothing here has been applied to AWS. Phase A's policy is in
`security/ec2_role_policy.json`.

## Principles
Individual logins with MFA. No root use. Least privilege with exact resource ARNs.
No access keys in code, `.env` or Git. EC2 uses an instance role. Tenant isolation is
also enforced in application code.

## Planned permissions for the application role
| Purpose | Actions | Resources |
|---|---|---|
| Telemetry and policies | dynamodb:PutItem, GetItem, Query | the two Phase A tables |
| Incidents | dynamodb:PutItem, GetItem, Query, UpdateItem | incidents table |
| Notifications | sns:Publish | the three banking topics only |
| CloudWatch metrics | cloudwatch:PutMetricData, limited to the namespace `BankingMonitoring` with a condition on `cloudwatch:namespace` | `*` (the API does not support resource ARNs) |
| CloudWatch logs | logs:CreateLogStream, logs:PutLogEvents | the application log group |

Alarms are created by a team member with a human role, not by the application.
The dashboard needs read-only DynamoDB access (GetItem, Query) and nothing else.

## Team access
Each member has an individual identity in the central account with only the
permissions their module needs. IAM Identity Center needs AWS Organizations.
Fallback: one IAM user per member with MFA. Review permissions before the demo.
