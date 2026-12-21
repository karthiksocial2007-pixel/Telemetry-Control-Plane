# AWS setup (region ap-south-1)

1. Give each member an individual login with MFA. Never share root.
2. Set a budget alert.
3. Create on-demand tables: TelemetryEvents (pk, sk) and
   ThresholdPolicies (tenant_id, metric_name), all String keys.
4. Create SNS topics telemetry-company-a, -b, -c and confirm subscriptions.
5. Create role TelemetryEC2Role for EC2 with ec2_role_policy.json
   (replace ACCOUNT_ID in the console only).
6. Attach the role to the instance. Store no access keys on it.
7. Stop the instance when idle.
