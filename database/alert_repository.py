from datetime import datetime, timezone
import threading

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


class IncidentNotFound(KeyError):
    """The incident does not exist for this tenant."""


class IncidentConflict(Exception):
    """The incident changed since it was read, so nothing was written."""


class IncidentAlreadyExists(IncidentConflict):
    """A conditional first-incident creation lost to another worker."""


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
        self._lock = threading.RLock()

    def save_incident(self, incident, conditional=False):
        """Write a whole record. Use only for new incidents: it replaces
        anything stored under the same key."""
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
            if conditional:
                try:
                    self.table.put_item(
                        Item=record,
                        ConditionExpression="attribute_not_exists(tenant_id) AND attribute_not_exists(incident_id)",
                    )
                except Exception as error:
                    details = getattr(error, "response", None) or {}
                    if details.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                        raise IncidentAlreadyExists(record["incident_id"]) from error
                    raise
            else:
                self.table.put_item(Item=record)
        else:
            key = (tenant_id, record["incident_id"])
            with self._lock:
                if conditional and key in self._store:
                    raise IncidentAlreadyExists(record["incident_id"])
                self._store[key] = record

        return dict(record)

    def claim_notification(self, tenant_id, incident_id, now, lease_seconds=120):
        """Atomically claim an eligible notification; return claim or None.

        Only notifications created by the retry-aware implementation carry
        notification_retry_version=1. Historical FAILED records are excluded.
        """
        import uuid
        from datetime import timedelta

        incidents = self.get_incidents_by_tenant(tenant_id)
        incident = next((i for i in incidents if i.get("incident_id") == incident_id), None)
        if not incident or incident.get("notification_retry_version") != 1:
            return None
        state = incident.get("notification_status", "PENDING")
        now_dt = now if isinstance(now, datetime) else datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        now_iso = now_dt.astimezone(timezone.utc).isoformat()
        attempt_count_raw = incident.get("notification_attempt_count")
        attempt_count = int(0 if attempt_count_raw is None else attempt_count_raw)
        expected = {
            "notification_status": state,
            "notification_attempt_count": attempt_count_raw,
            "notification_cycle": incident.get("notification_cycle"),
        }
        if state == "SENDING":
            expiry = incident.get("notification_claim_expires_at")
            if not expiry or datetime.fromisoformat(expiry.replace("Z", "+00:00")) > now_dt:
                return None
            expected["notification_claim_id"] = incident.get("notification_claim_id")
            expected["notification_claim_expires_at"] = expiry
        elif state in ("PENDING", "FAILED"):
            due = incident.get("notification_next_retry_at")
            if state == "FAILED":
                if not due or datetime.fromisoformat(due.replace("Z", "+00:00")) > now_dt:
                    return None
                expected["notification_next_retry_at"] = due
            expected["notification_claim_id"] = incident.get("notification_claim_id")
            expected["notification_claim_expires_at"] = incident.get("notification_claim_expires_at")
            if attempt_count >= 5:
                try:
                    self.update_incident_fields(
                        tenant_id, incident_id,
                        {"notification_status": "GAVE_UP", "notification_gave_up_at": now_iso},
                        expected=expected,
                    )
                except IncidentConflict:
                    pass
                return None
        else:
            return None

        if attempt_count >= 5:
            if state == "SENDING":
                try:
                    self.update_incident_fields(
                        tenant_id, incident_id,
                        {"notification_status": "GAVE_UP", "notification_gave_up_at": now_iso},
                        expected=expected,
                        remove=("notification_claim_id", "notification_claim_expires_at"),
                    )
                except IncidentConflict:
                    pass
            return None

        claim_id = uuid.uuid4().hex
        expires = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
        fields = {
            "notification_status": "SENDING",
            "notification_claim_id": claim_id,
            "notification_claim_expires_at": expires,
            "notification_attempt_count": attempt_count + 1,
            "notification_attempted_at": now_iso,
        }
        try:
            claimed = self.update_incident_fields(tenant_id, incident_id, fields, expected=expected)
        except IncidentConflict:
            return None
        return {"incident": claimed, "claim_id": claim_id, "attempt": attempt_count + 1}

    def finish_notification(self, tenant_id, incident_id, claim_id, sent,
                            message_id=None, error=None, now=None):
        """Record a result only if this worker still owns the current claim."""
        from datetime import timedelta
        now_dt = now or datetime.now(timezone.utc)
        if isinstance(now_dt, str):
            now_dt = datetime.fromisoformat(now_dt.replace("Z", "+00:00"))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        now_iso = now_dt.astimezone(timezone.utc).isoformat()
        incidents = self.get_incidents_by_tenant(tenant_id)
        incident = next((i for i in incidents if i.get("incident_id") == incident_id), None)
        if not incident:
            raise IncidentNotFound(incident_id)
        if (incident.get("notification_status") != "SENDING"
                or incident.get("notification_claim_id") != claim_id):
            raise IncidentConflict(f"Notification claim is no longer owned: {incident_id}")
        expiry = incident.get("notification_claim_expires_at")
        if not expiry or datetime.fromisoformat(expiry.replace("Z", "+00:00")) <= now_dt:
            raise IncidentConflict(f"Notification claim expired: {incident_id}")
        attempt = int(incident.get("notification_attempt_count", 1))
        if sent:
            fields = {"notification_status": "SENT", "notification_message_id": message_id or "unknown", "notification_sent_at": now_iso}
            remove = ("notification_error", "notification_next_retry_at", "notification_claim_id", "notification_claim_expires_at")
        elif error == "suppressed":
            fields = {"notification_status": "SUPPRESSED", "notification_suppressed_at": now_iso}
            remove = ("notification_claim_id", "notification_claim_expires_at")
        else:
            delays = (60, 300, 900, 3600)
            if attempt >= 5:
                fields = {"notification_status": "GAVE_UP", "notification_error": str(error or "SNS publish failed"), "notification_gave_up_at": now_iso}
            else:
                fields = {"notification_status": "FAILED", "notification_error": str(error or "SNS publish failed"), "notification_next_retry_at": (now_dt + timedelta(seconds=delays[attempt - 1])).isoformat()}
            remove = ("notification_claim_id", "notification_claim_expires_at")
        return self.update_incident_fields(
            tenant_id, incident_id, fields,
            expected={
                "notification_status": "SENDING",
                "notification_claim_id": claim_id,
                "notification_claim_expires_at": expiry,
            },
            remove=remove,
        )

    def get_incidents_by_tenant(self, tenant_id, severity=None, status=None):
        _validate_tenant(tenant_id)
        if self.table is not None:
            from boto3.dynamodb.conditions import Key

            query = {
                "KeyConditionExpression": Key("tenant_id").eq(tenant_id),
                "ConsistentRead": True,
            }
            items = []
            while True:
                response = self.table.query(**query)
                items.extend(response.get("Items", []))
                last_key = response.get("LastEvaluatedKey")
                if not last_key:
                    break
                query["ExclusiveStartKey"] = last_key
        else:
            with self._lock:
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

    def update_incident_fields(self, tenant_id, incident_id, fields,
                               expected=None, remove=()):
        """Change only the named fields of an existing incident.

        expected maps a field to the value it must still have (a tuple means
        any of those values, None means the field must be absent).
        Raises IncidentNotFound or IncidentConflict without writing anything.
        Returns the whole updated record.
        """
        _validate_tenant(tenant_id)
        expected = expected or {}
        key = (tenant_id, incident_id)
        missing = f"Incident {incident_id} not found for tenant {tenant_id}"
        changed = f"Incident {incident_id} changed since it was read"

        if self.table is None:
            with self._lock:
                incident = self._store.get(key)
                if incident is None:
                    raise IncidentNotFound(missing)
                for name, value in expected.items():
                    allowed = value if isinstance(value, tuple) else (value,)
                    if incident.get(name) not in allowed:
                        raise IncidentConflict(changed)
                incident.update(fields)
                for name in remove:
                    incident.pop(name, None)
                return dict(incident)

        names, values = {}, {}
        sets, removes = [], []
        conditions = ["attribute_exists(incident_id)"]

        for i, (name, value) in enumerate(fields.items()):
            names[f"#f{i}"] = name
            values[f":f{i}"] = value
            sets.append(f"#f{i} = :f{i}")
        for i, name in enumerate(remove):
            names[f"#r{i}"] = name
            removes.append(f"#r{i}")
        for i, (name, value) in enumerate(expected.items()):
            names[f"#c{i}"] = name
            if value is None:
                conditions.append(f"attribute_not_exists(#c{i})")
                continue
            allowed = value if isinstance(value, tuple) else (value,)
            placeholders = []
            for j, option in enumerate(allowed):
                values[f":c{i}_{j}"] = option
                placeholders.append(f":c{i}_{j}")
            conditions.append(f"#c{i} IN ({', '.join(placeholders)})")

        if sets:
            update = "SET " + ", ".join(sets)
            if removes:
                update += " REMOVE " + ", ".join(removes)
        elif removes:
            update = "REMOVE " + ", ".join(removes)
        else:
            raise ValueError("At least one field must be updated or removed")

        update_kwargs = {
            "Key": {"tenant_id": tenant_id, "incident_id": incident_id},
            "UpdateExpression": update,
            "ConditionExpression": " AND ".join(conditions),
            "ReturnValues": "ALL_NEW",
            "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
        }
        if names:
            update_kwargs["ExpressionAttributeNames"] = names
        if values:
            update_kwargs["ExpressionAttributeValues"] = values

        try:
            response = self.table.update_item(**update_kwargs)
        except Exception as error:
            details = getattr(error, "response", None) or {}
            code = details.get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
            # DynamoDB returns the old item only if one exists.
            if details.get("Item"):
                raise IncidentConflict(changed) from error
            raise IncidentNotFound(missing) from error

        return response["Attributes"]

    def update_incident_status(self, incident_id, status, tenant_id=None, updated_at=None):
        """Update an incident's status. Pass tenant_id to enforce strict tenant isolation.

        Allowed moves: OPEN to ACKNOWLEDGED, and OPEN or ACKNOWLEDGED to
        RESOLVED or OPEN. A resolved incident is never changed.
        """
        new_status = str(status).upper()
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")

        if tenant_id is None:
            if self.table is not None:
                raise ValueError("tenant_id is required when updating DynamoDB incidents")
            with self._lock:
                matches = [k for k in self._store if k[1] == incident_id]
            if not matches:
                raise IncidentNotFound(f"Incident not found: {incident_id}")
            tenant_id = matches[0][0]

        ts = updated_at or _utc_now()
        fields = {"status": new_status}
        if new_status == "ACKNOWLEDGED":
            fields["acknowledged_at"] = ts
            allowed = ("OPEN",)
        else:
            if new_status == "RESOLVED":
                fields["resolved_at"] = ts
            allowed = ("OPEN", "ACKNOWLEDGED")

        record = self.update_incident_fields(
            tenant_id, incident_id, fields, expected={"status": allowed}
        )
        if self.table is not None:
            return {"tenant_id": tenant_id, "incident_id": incident_id, "status": new_status}
        return record
