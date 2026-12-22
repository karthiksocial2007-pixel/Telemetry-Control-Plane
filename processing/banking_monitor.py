"""Phase B banking telemetry evaluation and incident lifecycle."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from config.banking_schema import classify_value, get_thresholds
from config.aws_config import load_aws_config
from notifications.sns_alerts import SnsNotifier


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

            thresholds = get_thresholds(metric_name)
            threshold = thresholds[
                "critical" if severity == "CRITICAL" else "warning"
            ]

            tenant_id = event["tenant_id"]
            resource_id = event["resource_id"]
            event_id = event["event_id"]

            existing_incident = None
            incidents = alert_repository.get_incidents_by_tenant(tenant_id)

            for incident in incidents:
                same_resource = incident.get("resource_id") == resource_id
                same_metric = incident.get("metric_name") == metric_name
                active = incident.get("status") in ("OPEN", "ACKNOWLEDGED")

                if same_resource and same_metric and active:
                    existing_incident = incident
                    break

            if existing_incident:
                if existing_incident.get("event_id") == event_id:
                    continue

                existing_incident["recurring"] = True
                existing_incident["occurrence_count"] = (
                    int(existing_incident.get("occurrence_count", 1)) + 1
                )
                existing_incident["last_seen_at"] = event["timestamp"]
                existing_incident["updated_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )
                existing_incident["event_id"] = event_id
                existing_incident["metric_value"] = Decimal(str(metric_value))
                existing_incident["threshold"] = Decimal(str(threshold))

                alert_repository.save_incident(existing_incident)
                counts["recurring_updates"] += 1
                continue

            incident = {
                "incident_id": "INC_" + uuid.uuid4().hex.upper(),
                "tenant_id": tenant_id,
                "service_name": event["service_name"],
                "severity": severity,
                "description": (
                    f"{metric_name} threshold breached: "
                    f"value={metric_value}, threshold={threshold}"
                ),
                "status": "OPEN",
                "timestamp": event["timestamp"],
                "resource_id": resource_id,
                "metric_name": metric_name,
                "metric_value": Decimal(str(metric_value)),
                "threshold": Decimal(str(threshold)),
                "event_id": event_id,
                "recurring": False,
                "occurrence_count": 1,
            }

            # Save the incident before attempting notification.
            alert_repository.save_incident(incident)
            counts["incidents_created"] += 1

            # Initialize the notifier only when a new incident is created.
            try:
                if notifier is None:
                    config = load_aws_config()
                    notifier = SnsNotifier(
                        topic_arns=config["sns_topic_arns"]
                    )

                result = notifier.send(incident)

                incident["notification_attempted_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )

                if result.get("sent"):
                    incident["notification_status"] = "SENT"
                    incident["notification_message_id"] = (
                        result.get("message_id")
                    )
                    counts["notifications_sent"] += 1

                elif result.get("error") == "suppressed":
                    incident["notification_status"] = "SUPPRESSED"
                    counts["notifications_suppressed"] += 1

                else:
                    incident["notification_status"] = "FAILED"
                    incident["notification_error"] = (
                        str(result.get("error") or "Unknown SNS error")
                    )
                    counts["notifications_failed"] += 1

                alert_repository.save_incident(incident)

            except Exception as notification_error:
                counts["notifications_failed"] += 1
                incident["notification_status"] = "FAILED"
                incident["notification_error"] = str(notification_error)
                incident["notification_attempted_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )

                try:
                    alert_repository.save_incident(incident)
                except Exception as save_error:
                    print(
                        "Could not save notification failure for "
                        f"{incident['incident_id']}: {save_error}"
                    )

                print(
                    f"SNS notification failed for "
                    f"{incident['incident_id']}: {notification_error}"
                )

        except Exception as error:
            counts["failed"] += 1
            print(
                f"Processing failed for event "
                f"{event.get('event_id')}: {error}"
            )

    return counts
