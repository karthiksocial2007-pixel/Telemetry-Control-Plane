# Database design (proposal for Phase B)

Status: PROPOSAL. Phase A tables are implemented in `database/dynamodb_client.py`
(documented in `docs/database.md`). Everything marked "proposed" is for Member 3
to confirm or change. Member 3 must tell Member 1 about any contract change.

## Implemented in Phase A
| Table | Partition key | Sort key |
|---|---|---|
| TelemetryEvents | `pk` = `tenant_id#resource_id` | `sk` = `timestamp#event_id` |
| ThresholdPolicies | `tenant_id` | `metric_name` |

## Proposed for banking
### Telemetry (reuse TelemetryEvents)
Same keys. Banking resource IDs are unique across tenants and each maps to one
service, so queries by service need no extra index: look up the resource of that
service for the tenant. Store the eight event fields, including `service_name`.

### Incidents (proposed table `BankingIncidents`)
| Key | Value |
|---|---|
| partition `tenant_id` | institution |
| sort `sk` | `timestamp#incident_id` |
Attributes: the incident fields in `config/alert_schema.json`.
To list open incidents, query the tenant and filter by status at first. Add a
secondary index on `status` only if the dashboard needs it.
Status changes should use a conditional update so two people cannot overwrite each other.

### Institutions (proposed table `BankingInstitutions`, optional)
Partition `tenant_id`; attributes name and status. The list is small and fixed in
`config/event_schema.json`, so Member 3 may read it from config instead.

## Rules
Always query, never scan. Convert numbers to Decimal on write and back on read.
Check tenant ownership in code. Use on-demand capacity. Wrap AWS errors in
`StorageError`. Table names come from `config/settings.json`.
