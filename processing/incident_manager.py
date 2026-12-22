from datetime import datetime, timezone

VALID_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED")


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class IncidentManager:
    """Creates, deduplicates, and manages the lifecycle of banking incidents."""

    def __init__(self, repository=None, notifier=None):
        """
        repository: optional Member 3 alert repository exposing save_incident(incident)
                    and optionally update_incident_status(incident_id, status)
        notifier:   optional Member 4 notifier exposing send(incident)
        """
        self.repository = repository
        self.notifier = notifier
        self._counter = 0
        # Key: incident_id -> incident dict
        self._incidents = {}
        # Key: (tenant_id, service_name) -> active incident_id (status != RESOLVED)
        self._active_by_service = {}

    def _next_incident_id(self):
        self._counter += 1
        return f"INC-{self._counter:03d}"

    def _persist(self, incident):
        if self.repository is not None and hasattr(self.repository, "save_incident"):
            self.repository.save_incident(dict(incident))

    def _notify(self, incident):
        if self.notifier is not None and hasattr(self.notifier, "send"):
            return self.notifier.send(dict(incident))
        return None

    def create_or_update_incident(
        self,
        tenant_id,
        service_name,
        severity,
        description,
        detected_at=None,
        metrics=None,
        correlated_services=None,
        reason=None,
        recurring=False,
        observed_value=None,
    ):
        """Create a new incident or update an active one to prevent duplicates.

        Returns {"incident": dict, "created": bool, "notification": dict | None}.
        """
        if not tenant_id or not service_name:
            raise ValueError("tenant_id and service_name are required")

        severity = str(severity).upper()
        if severity not in ("WARNING", "CRITICAL"):
            raise ValueError(f"Unsupported severity: {severity}")

        detected_at = detected_at or _utc_now()
        key = (tenant_id, service_name)
        active_id = self._active_by_service.get(key)

        if active_id and active_id in self._incidents:
            incident = self._incidents[active_id]
            escalated = incident["severity"] == "WARNING" and severity == "CRITICAL"
            if escalated:
                incident["severity"] = "CRITICAL"
            if recurring:
                incident["recurring"] = True
            if correlated_services:
                existing = set(incident.get("correlated_services") or [])
                incident["correlated_services"] = sorted(existing | set(correlated_services))
            if metrics:
                incident.setdefault("metrics", {}).update(metrics)
            if observed_value is not None:
                incident["observed_value"] = observed_value
            if reason:
                incident["reason"] = reason
            incident["description"] = description

            self._persist(incident)
            notification = self._notify(incident) if escalated else None
            return {"incident": dict(incident), "created": False, "notification": notification}

        incident_id = self._next_incident_id()
        incident = {
            "incident_id": incident_id,
            "tenant_id": tenant_id,
            "service_name": service_name,
            "severity": severity,
            "description": description,
            "status": "OPEN",
            "detected_at": detected_at,
            "acknowledged_at": None,
            "resolved_at": None,
            "metrics": dict(metrics) if metrics else {},
            "correlated_services": sorted(correlated_services) if correlated_services else [],
            "reason": reason or description,
            "recurring": bool(recurring),
        }
        if observed_value is not None:
            incident["observed_value"] = observed_value

        self._incidents[incident_id] = incident
        self._active_by_service[key] = incident_id

        self._persist(incident)
        notification = self._notify(incident)
        return {"incident": dict(incident), "created": True, "notification": notification}

    def update_status(self, tenant_id, incident_id, new_status, updated_at=None):
        """Update incident status (OPEN, ACKNOWLEDGED, RESOLVED) with tenant verification."""
        status = str(new_status).upper()
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {new_status}")

        incident = self._incidents.get(incident_id)
        if incident is None:
            raise KeyError(f"Incident not found: {incident_id}")
        if incident["tenant_id"] != tenant_id:
            raise PermissionError("Cannot modify an incident belonging to another tenant")

        timestamp = updated_at or _utc_now()
        incident["status"] = status
        if status == "ACKNOWLEDGED":
            incident["acknowledged_at"] = timestamp
        elif status == "RESOLVED":
            incident["resolved_at"] = timestamp
            key = (incident["tenant_id"], incident["service_name"])
            if self._active_by_service.get(key) == incident_id:
                self._active_by_service.pop(key, None)

        if self.repository is not None and hasattr(self.repository, "update_incident_status"):
            self.repository.update_incident_status(incident_id, status)

        return dict(incident)

    def get_incident(self, tenant_id, incident_id):
        """Retrieve a single incident scoped to tenant_id."""
        incident = self._incidents.get(incident_id)
        if incident is None or incident["tenant_id"] != tenant_id:
            return None
        return dict(incident)

    def list_incidents(self, tenant_id, status=None):
        """List incidents belonging to tenant_id, optionally filtered by status."""
        results = [
            dict(inc)
            for inc in self._incidents.values()
            if inc["tenant_id"] == tenant_id and (status is None or inc["status"] == status)
        ]
        return results
