"""Retry eligible Phase B SNS notifications without requiring new readings.

Run once: python -m tools.retry_notifications
Run continuously: python -m tools.retry_notifications --loop
"""
import argparse
import time
from datetime import datetime, timezone

from config.aws_config import load_aws_config
from database.alert_repository import AlertRepository, IncidentConflict
from notifications.sns_alerts import SnsNotifier

TENANTS = ("BANK_A", "BANK_B", "BANK_C")


def _parse_time(value):
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _current_time(now=None, clock=None):
    """Return a fresh UTC timestamp for each operation unless a fixed `now` is supplied."""
    if clock is not None:
        return _parse_time(clock())
    if callable(now):
        return _parse_time(now())
    if now is not None:
        return _parse_time(now)
    return datetime.now(timezone.utc)


def _is_claim_candidate(incident, now_dt):
    if incident.get("notification_retry_version") != 1:
        return False
    state = incident.get("notification_status")
    if state == "PENDING":
        return True
    if state == "FAILED":
        due = incident.get("notification_next_retry_at")
        return bool(due) and _parse_time(due) <= now_dt
    if state == "SENDING":
        expiry = incident.get("notification_claim_expires_at")
        return bool(expiry) and _parse_time(expiry) <= now_dt
    return False


def run_once(repository, notifier=None, now=None, clock=None):
    counts = {"claimed": 0, "sent": 0, "failed": 0, "gave_up": 0}

    if notifier is not None and isinstance(notifier, SnsNotifier):
        # Phase B's durable repository retry budget owns retries; prevent
        # an injected notifier's legacy application loop from multiplying them.
        notifier.max_attempts = 1
        notifier._sns.max_attempts = 1

    for tenant_id in TENANTS:
        for incident in repository.get_incidents_by_tenant(tenant_id):
            # Take a fresh timestamp per incident so long-running batches never
            # issue claims with stale timestamps that expire immediately.
            claim_now = _current_time(now, clock)
            if not _is_claim_candidate(incident, claim_now):
                continue
            attempt_before = int(incident.get("notification_attempt_count", 0))
            try:
                claim = repository.claim_notification(
                    tenant_id, incident["incident_id"], claim_now, 120
                )
            except IncidentConflict:
                continue
            if not claim:
                if attempt_before >= 5:
                    current = next(
                        (
                            item for item in repository.get_incidents_by_tenant(tenant_id)
                            if item.get("incident_id") == incident["incident_id"]
                        ),
                        None,
                    )
                    if current and current.get("notification_status") == "GAVE_UP":
                        counts["gave_up"] += 1
                continue
            counts["claimed"] += 1
            latest = claim["incident"]
            if notifier is None:
                config = load_aws_config()
                notifier = SnsNotifier(
                    topic_arns=config["sns_topic_arns"],
                    max_attempts=1,
                )
            try:
                result = notifier.send(latest)
            except Exception as exc:
                finished = None
                finish_now = _current_time(now, clock)
                try:
                    finished = repository.finish_notification(
                        tenant_id, incident["incident_id"], claim["claim_id"],
                        sent=False, error=str(exc), now=finish_now,
                    )
                except Exception:
                    pass  # lease expiry permits recovery
                counts["failed"] += 1
                if finished and finished.get("notification_status") == "GAVE_UP":
                    counts["gave_up"] += 1
                continue

            sent = bool(result.get("sent"))
            finish_now = _current_time(now, clock)
            try:
                finished = repository.finish_notification(
                    tenant_id, incident["incident_id"], claim["claim_id"],
                    sent=sent, message_id=result.get("message_id"),
                    error=result.get("error"), now=finish_now,
                )
            except IncidentConflict:
                # Claim was superseded (e.g., escalation or genuine lease expiry).
                continue
            except Exception as save_error:
                # Never downgrade a succeeded delivery to FAILED; leave the
                # lease to expire for safe recovery.
                print(
                    "Could not save notification outcome for "
                    f"{incident['incident_id']}: {save_error}"
                )
                continue

            if sent:
                counts["sent"] += 1
            elif finished.get("notification_status") == "GAVE_UP":
                counts["failed"] += 1
                counts["gave_up"] += 1
            elif finished.get("notification_status") != "SUPPRESSED":
                counts["failed"] += 1
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true", help="run every 60 seconds")
    args = parser.parse_args(argv)
    import boto3
    config = load_aws_config()
    resource = boto3.resource("dynamodb", region_name=config["region"])
    repository = AlertRepository(table=resource.Table(config["alerts_table"]))
    while True:
        try:
            print(run_once(repository))
        except KeyboardInterrupt:
            break
        except Exception as exc:
            if not args.loop:
                raise
            print(f"Retry cycle failed: {exc}")
        if not args.loop:
            break
        try:
            time.sleep(60)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
