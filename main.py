import argparse
import json
import os

from config.logging_setup import log_event
from config.schema import TENANTS, StorageError
from database.dynamodb_client import DynamoStore, InMemoryStore
from ingestion.ingestion_pipeline import process_telemetry_batch
from notifications.sns_alerts import ConsoleNotifier, SnsNotifier
from processing.threshold_engine import MonitoringEngine
from reporting.health_summary import health_summary

SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "config", "settings.json")


def build_backend(backend):
    """Return (store, notifier) for the chosen backend."""
    if backend == "memory":
        return InMemoryStore(), ConsoleNotifier()

    with open(SETTINGS_PATH, encoding="utf-8") as file:
        settings = json.load(file)

    topic_arns = {}
    for tenant_id in TENANTS:
        name = f"SNS_TOPIC_{tenant_id}"
        if not os.environ.get(name):
            raise SystemExit(f"Set the environment variable {name}")
        topic_arns[tenant_id] = os.environ[name]

    import boto3

    store = DynamoStore(settings["region"], settings["events_table"],
                        settings["policies_table"])
    client = boto3.client("sns", region_name=settings["region"])
    return store, SnsNotifier(topic_arns, client=client)


def process_events(events, store, engine, notifier):
    """Store, evaluate and notify. One failed event does not stop the rest."""
    counts = {"saved": 0, "duplicates": 0, "failed": 0,
              "alerts": 0, "sent": 0}
    for event in events:
        ids = {"tenant_id": event["tenant_id"], "event_id": event["event_id"]}
        try:
            if not store.save_event(event):
                counts["duplicates"] += 1
                log_event("duplicate_skipped", **ids)
                continue
        except StorageError as error:
            counts["failed"] += 1
            log_event("storage_failed", "ERROR", error=str(error), **ids)
            continue

        counts["saved"] += 1
        log_event("event_saved", **ids)

        alert = engine.evaluate(event)
        if alert is None:
            continue
        counts["alerts"] += 1
        result = notifier.send(alert)
        if result["sent"]:
            counts["sent"] += 1
            log_event("alert_sent", severity=alert["severity"], **ids)
        else:
            log_event("alert_not_sent", "WARNING", error=result["error"], **ids)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description="Telemetry control plane")
    parser.add_argument("--backend", choices=["memory", "aws"],
                        default="memory")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--scenario", choices=["random", "normal", "high"],
                        default="random")
    args = parser.parse_args(argv)

    store, notifier = build_backend(args.backend)
    engine = MonitoringEngine(store.get_policy)

    batch = process_telemetry_batch(args.count, args.scenario)
    for item in batch["rejected"]:
        log_event("event_rejected", "WARNING", error=item["errors"])

    counts = process_events(batch["accepted"], store, engine, notifier)
    log_event("run_complete", **counts)

    for tenant_id in TENANTS:
        try:
            print(json.dumps(health_summary(store, tenant_id), indent=2))
        except StorageError as error:
            log_event("summary_failed", "ERROR", tenant_id=tenant_id,
                      error=str(error))


if __name__ == "__main__":
    main()