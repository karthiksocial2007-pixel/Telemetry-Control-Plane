"""Phase B banking telemetry evaluation and incident lifecycle."""

import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from config.banking_schema import classify_value, get_thresholds
from config.aws_config import load_aws_config
from database.alert_repository import IncidentConflict
from notifications.sns_alerts import SnsNotifier


MAX_WRITE_ATTEMPTS = 5


def _parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _is_replay(matches, event_time, duplicate):
    """True if this reading was already covered by an existing incident."""
    for incident in matches:
        if incident.get("status") == "RESOLVED":
            resolved_at = incident.get("resolved_at")
            # resolved_at is stored to whole seconds, hence the extra second.
            if resolved_at and event_time < (
                _parse_time(resolved_at) + timedelta(seconds=1)
            ):
                return True
        elif duplicate:
            seen = incident.get("last_seen_at") or incident.get("timestamp")
            if seen and event_time <= _parse_time(seen):
                return True
    return False


def _notify(incident, alert_repository, notifier, counts):
    """Claim and deliver exactly one application-level SNS attempt."""
    now = datetime.now(timezone.utc)
    try:
        claim = alert_repository.claim_notification(
            incident["tenant_id"], incident["incident_id"], now, lease_seconds=120
        )
    except Exception as claim_error:
        print(f"Could not claim notification for {incident['incident_id']}: {claim_error}")
        return notifier
    if not claim:
        return notifier

    try:
        if notifier is None:
            config = load_aws_config()
            notifier = SnsNotifier(
                topic_arns=config["sns_topic_arns"],
                max_attempts=1,
            )
        if isinstance(notifier, SnsNotifier):
            # Phase B's durable repository retry budget owns retries; prevent
            # the notifier's legacy application loop from multiplying them.
            notifier.max_attempts = 1
            notifier._sns.max_attempts = 1
        # Read current incident status after claiming so a resolved incident is
        # explicitly reported as resolved rather than silently discarded.
        latest = next(
            item for item in alert_repository.get_incidents_by_tenant(incident["tenant_id"])
            if item["incident_id"] == incident["incident_id"]
        )
        result = notifier.send(latest)
    except Exception as notification_error:
        try:
            alert_repository.finish_notification(
                incident["tenant_id"], incident["incident_id"], claim["claim_id"],
                sent=False, error=str(notification_error),
            )
        except Exception:
            pass
        counts["notifications_failed"] += 1
        print(f"SNS notification failed for {incident['incident_id']}: {notification_error}")
        return notifier

    sent = bool(result.get("sent"))
    suppressed = not sent and result.get("error") == "suppressed"
    try:
        alert_repository.finish_notification(
            incident["tenant_id"], incident["incident_id"], claim["claim_id"],
            sent=sent, message_id=result.get("message_id"), error=result.get("error"),
        )
    except IncidentConflict:
        # Claim was superseded (e.g., severity escalation or lease expiry);
        # preserve the newer notification state without downgrading it.
        return notifier
    except Exception as save_error:
        # If publish accepted but result persistence failed, leave the claim in
        # SENDING so lease expiry permits recovery instead of recording FAILED.
        # A duplicate delivery is possible; SNS delivery is not exactly-once.
        print(
            "Could not save notification outcome for "
            f"{incident['incident_id']}: {save_error}"
        )
        return notifier

    if sent:
        counts["notifications_sent"] += 1
    elif suppressed:
        counts["notifications_suppressed"] += 1
    else:
        counts["notifications_failed"] += 1
    return notifier


def _apply_reading(event, event_saved, severity, alert_repository, counts):
    """Record one abnormal reading against its incident.

    Returns the incident if it needs a notification, else None.
    Raises IncidentConflict if the incident changed while being updated.
    """
    metric_name = event["metric_name"]
    metric_value = event["metric_value"]
    thresholds = get_thresholds(metric_name)
    threshold = thresholds[
        "critical" if severity == "CRITICAL" else "warning"
    ]

    tenant_id = event["tenant_id"]
    resource_id = event["resource_id"]
    event_id = event["event_id"]

    matches = [
        incident
        for incident in alert_repository.get_incidents_by_tenant(tenant_id)
        if incident.get("resource_id") == resource_id
        and incident.get("metric_name") == metric_name
    ]

    if _is_replay(
        matches, _parse_time(event["timestamp"]), not event_saved
    ):
        counts["replays_ignored"] += 1
        return None

    existing_incident = next(
        (
            incident
            for incident in matches
            if incident.get("status") in ("OPEN", "ACKNOWLEDGED")
        ),
        None,
    )

    if existing_incident:
        if existing_incident.get("event_id") == event_id:
            return None

        previous_count = existing_incident.get("occurrence_count")
        expected = {
            "status": existing_incident["status"],
            "occurrence_count": previous_count,
        }
        changes = {
            "recurring": True,
            "occurrence_count": int(1 if previous_count is None else previous_count) + 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        previous = existing_incident.get("last_seen_at") or existing_incident.get("timestamp")
        is_latest = not previous or _parse_time(event["timestamp"]) >= _parse_time(previous)
        if is_latest:
            changes.update({
                "last_seen_at": event["timestamp"],
                "event_id": event_id,
                "metric_value": Decimal(str(metric_value)),
            })

        # Severity only rises while an incident is active.
        escalated = (
            existing_incident.get("severity") == "WARNING"
            and severity == "CRITICAL"
        )
        if escalated:
            changes["severity"] = "CRITICAL"
            changes["description"] = (
                f"{metric_name} threshold breached: "
                f"value={metric_value}, threshold={threshold}"
            )
            # A higher-severity notification supersedes any in-flight claim.
            changes.update({
                "notification_status": "PENDING",
                "notification_retry_version": 1,
                "notification_attempt_count": 0,
                "notification_cycle": int(existing_incident.get("notification_cycle", 1)) + 1,
            })
        if changes.get("severity", existing_incident.get("severity")) == severity:
            changes["threshold"] = Decimal(str(threshold))

        updated = alert_repository.update_incident_fields(
            tenant_id,
            existing_incident["incident_id"],
            changes,
            expected=expected,
            remove=(
                "notification_claim_id", "notification_claim_expires_at",
                "notification_next_retry_at", "notification_error",
                "notification_message_id", "notification_sent_at",
                "notification_gave_up_at", "notification_suppressed_at",
            ) if escalated else (),
        )
        counts["recurring_updates"] += 1

        if escalated:
            counts["escalations"] += 1
            return updated
        return None

    # Generation is derived from the consistent tenant query. Concurrent
    # workers see the same history and therefore compute the same ID; the
    # conditional put below is the atomic arbiter (never count-then-overwrite).
    generation = max(
        (int(item.get("incident_generation", 0)) for item in matches),
        default=0,
    )
    if generation == 0 and matches:
        generation = len(matches)
    generation += 1
    identity = "|".join((tenant_id, resource_id, metric_name, str(generation)))
    incident_id = "INC_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32].upper()
    incident = {
        "incident_id": incident_id,
        "incident_generation": generation,
        "tenant_id": tenant_id,
        "service_name": event["service_name"],
        "severity": severity,
        "description": (
            f"{metric_name} threshold breached: "
            f"value={metric_value}, threshold={threshold}"
        ),
        "status": "OPEN",
        "timestamp": event["timestamp"],
        "last_seen_at": event["timestamp"],
        "resource_id": resource_id,
        "metric_name": metric_name,
        "metric_value": Decimal(str(metric_value)),
        "threshold": Decimal(str(threshold)),
        "event_id": event_id,
        "recurring": False,
        "occurrence_count": 1,
        "notification_status": "PENDING",
        "notification_retry_version": 1,
        "notification_attempt_count": 0,
        "notification_cycle": 1,
    }

    # Conditional creation prevents two workers from creating duplicate rows.
    alert_repository.save_incident(incident, conditional=True)
    counts["incidents_created"] += 1
    return incident


def process_banking_events(events, store, alert_repository, notifier=None):
    counts = {
        "saved": 0,
        "duplicates": 0,
        "failed": 0,
        "incidents_created": 0,
        "recurring_updates": 0,
        "notifications_sent": 0,
        "notifications_failed": 0,
        "notifications_suppressed": 0,
        "replays_ignored": 0,
        "escalations": 0,
    }

    for event in events:
        try:
            event_saved = store.save_event(event)

            if event_saved:
                counts["saved"] += 1
            else:
                counts["duplicates"] += 1

            metric_name = event["metric_name"]
            metric_value = event["metric_value"]
            severity = classify_value(metric_name, metric_value)

            if severity == "NORMAL":
                continue

            for attempt in range(1, MAX_WRITE_ATTEMPTS + 1):
                try:
                    to_notify = _apply_reading(
                        event, event_saved, severity, alert_repository, counts
                    )
                    break
                except IncidentConflict:
                    # Someone else changed it: read again and re-decide.
                    if attempt == MAX_WRITE_ATTEMPTS:
                        raise

            if to_notify:
                notifier = _notify(to_notify, alert_repository, notifier, counts)

        except Exception as error:
            counts["failed"] += 1
            print(
                f"Processing failed for event "
                f"{event.get('event_id')}: {error}"
            )

    return counts
