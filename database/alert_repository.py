from datetime import datetime, timezone

VALID_TENANTS = ("BANK_A", "BANK_B", "BANK_C")
VALID_SEVERITIES = ("WARNING", "CRITICAL")
VALID_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED")
REQUIRED_INCIDENT_FIELDS = (
    "incident_id",
    "tenant_id",
    "service_name",
    "severity",
    "description",
    "status",
)


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_tenant(tenant_id):
    if tenant_id not in VALID_TENANTS:
        raise ValueError(f"Invalid tenant_id: {tenant_id}. Must be one of {VALID_TENANTS}")


class AlertRepository:
    """Stores and manages banking incidents with strict tenant isolation."""

    def __init__(self, table=None):
        """
        table: optional boto3 DynamoDB Table resource for BankingIncidents.
               If None, operates using an in-memory store for local dev and testing.
        """
        self.table = table
        # Key: (tenant_id, incident_id) -> incident dict
        self._store = {}

    def save_incident(self, incident):
        if not isinstance(incident, dict):
            raise ValueError("Incident must be a dictionary")

        for field in REQUIRED_INCIDENT_FIELDS:
            if not incident.get(field):
                raise ValueError(f"Missing required incident field: {field}")

        tenant_id = incident["tenant_id"]
        _validate_tenant(tenant_id)

        severity = str(incident["severity"]).upper()
        if severity not in VALID_SEVERITIES:
            raise ValueError(f"Invalid severity: {severity}")

        status = str(incident["status"]).upper()
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")

        record = dict(incident)
        record["severity"] = severity
        record["status"] = status
        record.setdefault("detected_at", _utc_now())

        if self.table is not None:
            self.table.put_item(Item=record)
        else:
            self._store[(tenant_id, record["incident_id"])] = record

        return dict(record)

    def get_incidents_by_tenant(self, tenant_id, severity=None, status=None):
        _validate_tenant(tenant_id)
        if self.table is not None:
            from boto3.dynamodb.conditions import Key

            response = self.table.query(
                KeyConditionExpression=Key("tenant_id").eq(tenant_id)
            )
            items = response.get("Items", [])
        else:
            items = [
                dict(inc)
                for (t_id, _), inc in self._store.items()
                if t_id == tenant_id
            ]

        if severity is not None:
            sev = str(severity).upper()
            items = [i for i in items if i.get("severity") == sev]
        if status is not None:
            st = str(status).upper()
            items = [i for i in items if i.get("status") == st]

        return items

    def update_incident_status(self, incident_id, status, tenant_id=None, updated_at=None):
        """Update an incident's status. Pass tenant_id to enforce strict tenant isolation."""
        new_status = str(status).upper()
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")

        ts = updated_at or _utc_now()

        if self.table is not None:
            if not tenant_id:
                raise ValueError("tenant_id is required when updating DynamoDB incidents")
            _validate_tenant(tenant_id)
            update_expr = "SET #st = :st"
            expr_names = {"#st": "status"}
            expr_vals = {":st": new_status}
            if new_status == "ACKNOWLEDGED":
                update_expr += ", acknowledged_at = :ts"
                expr_vals[":ts"] = ts
            elif new_status == "RESOLVED":
                update_expr += ", resolved_at = :ts"
                expr_vals[":ts"] = ts
            self.table.update_item(
                Key={"tenant_id": tenant_id, "incident_id": incident_id},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_vals,
            )
            return {"tenant_id": tenant_id, "incident_id": incident_id, "status": new_status}

        # In-memory mode
        if tenant_id is not None:
            _validate_tenant(tenant_id)
            key = (tenant_id, incident_id)
            if key not in self._store:
                raise KeyError(f"Incident {incident_id} not found for tenant {tenant_id}")
            incident = self._store[key]
        else:
            matches = [k for k in self._store if k[1] == incident_id]
            if not matches:
                raise KeyError(f"Incident not found: {incident_id}")
            incident = self._store[matches[0]]

        incident["status"] = new_status
        if new_status == "ACKNOWLEDGED":
            incident["acknowledged_at"] = ts
        elif new_status == "RESOLVED":
            incident["resolved_at"] = ts
        return dict(incident)
