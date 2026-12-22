# CloudWatch Alarms (Member 4)

## Scope
Member 1 owns the foundational CloudWatch setup and IAM permissions. Member 4 defines the alarm rules and links them to the tenant SNS topics without duplicating application-level alerts.

## Recommended Alarms
- **EC2 CPU Utilization:** Warning `> 70%`, Critical `> 90%` (5-minute evaluation window).
- **EC2 Status Check Failed:** Alarm when `StatusCheckFailed >= 1` for 2 consecutive periods.
- **EC2 Network In/Out:** Monitor for unexpected traffic spikes.
- **Custom Namespace (`BankingMonitoring`):** Optional alarms on `FailedRequests` and `ResponseTime` scoped by `TenantId` and `ServiceName` dimensions.

## Noise Reduction
- Use application-level `IncidentManager` + `SnsNotifier` for service-level correlated banking alerts.
- Use CloudWatch alarms strictly for host/EC2 infrastructure health so subscribers do not receive duplicate notifications for the same event.
