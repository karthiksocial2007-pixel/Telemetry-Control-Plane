import unittest

from config.schema import StorageError
from database.dynamodb_client import InMemoryStore
from ingestion.ingestion_pipeline import process_telemetry_batch
from main import process_events
from processing.threshold_engine import MonitoringEngine


class FakeNotifier:
    def __init__(self):
        self.alerts = []

    def send(self, alert):
        self.alerts.append(alert)
        return {"sent": True, "message_id": "fake", "error": None}


class FailOnceStore(InMemoryStore):
    failed = False

    def save_event(self, event):
        if not self.failed:
            self.failed = True
            raise StorageError("forced failure")
        return super().save_event(event)


def run(events, store):
    notifier = FakeNotifier()
    engine = MonitoringEngine(store.get_policy)
    return process_events(events, store, engine, notifier), notifier


def high_events(count):
    return process_telemetry_batch(count, "high")["accepted"]


class IntegrationTests(unittest.TestCase):
    def test_end_to_end(self):
        counts, notifier = run(high_events(10), InMemoryStore())
        self.assertEqual(counts["saved"], 10)
        self.assertGreaterEqual(len(notifier.alerts), 1)

    def test_duplicate_not_notified_twice(self):
        event = high_events(1)[0]
        counts, notifier = run([event, event], InMemoryStore())
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(len(notifier.alerts), 1)

    def test_storage_error_does_not_stop_batch(self):
        counts, _ = run(high_events(3), FailOnceStore())
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(counts["saved"], 2)


if __name__ == "__main__":
    unittest.main()
