from datetime import datetime, timezone

VALID_TENANTS = ("BANK_A", "BANK_B", "BANK_C")
REQUIRED_FIELDS = ("tenant_id", "service_name", "timestamp")


def _parse_timestamp(ts_str):
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(timezone.utc)


def _validate_tenant(tenant_id):
    if tenant_id not in VALID_TENANTS:
        raise ValueError(f"Invalid tenant_id: {tenant_id}. Must be one of {VALID_TENANTS}")


class TelemetryRepository:
    """Stores and queries banking telemetry events with strict tenant isolation."""

    def __init__(self, table=None):
        """
        table: optional boto3 DynamoDB Table resource for TelemetryEvents.
               If None, operates using an in-memory store for local dev and testing.
        """
        self.table = table
        # Key: tenant_id -> list of event dicts
        self._store = {}

    def save_telemetry(self, event):
        if not isinstance(event, dict):
            raise ValueError("Telemetry event must be a dictionary")

        for field in REQUIRED_FIELDS:
            if not event.get(field):
                raise ValueError(f"Missing required field: {field}")

        tenant_id = event["tenant_id"]
        _validate_tenant(tenant_id)
        # Validate timestamp format early
        _parse_timestamp(event["timestamp"])

        record = dict(event)
        if not record.get("event_id"):
            record["event_id"] = f"{record['service_name']}#{record['timestamp']}"

        if self.table is not None:
            record_to_store = dict(record)
            record_to_store["timestamp_event_id"] = f"{record['timestamp']}#{record['event_id']}"
            self.table.put_item(Item=record_to_store)
        else:
            self._store.setdefault(tenant_id, []).append(record)

        return record

    def get_telemetry_by_tenant(self, tenant_id):
        _validate_tenant(tenant_id)
        if self.table is not None:
            from boto3.dynamodb.conditions import Key

            response = self.table.query(
                KeyConditionExpression=Key("tenant_id").eq(tenant_id)
            )
            items = response.get("Items", [])
        else:
            items = list(self._store.get(tenant_id, []))

        return sorted(items, key=lambda x: _parse_timestamp(x["timestamp"]))

    def get_telemetry_by_service(self, tenant_id, service_name):
        records = self.get_telemetry_by_tenant(tenant_id)
        return [r for r in records if r.get("service_name") == service_name]

    def get_telemetry_by_time_range(self, tenant_id, start_time, end_time):
        start_dt = _parse_timestamp(start_time) if start_time else None
        end_dt = _parse_timestamp(end_time) if end_time else None
        records = self.get_telemetry_by_tenant(tenant_id)

        result = []
        for r in records:
            ts = _parse_timestamp(r["timestamp"])
            if start_dt and ts < start_dt:
                continue
            if end_dt and ts > end_dt:
                continue
            result.append(r)
        return result
