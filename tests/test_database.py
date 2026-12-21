"""Unit tests for Member 3: database and reporting.

Uses only unittest, needs no network or AWS, writes no files.
Run:  python -m unittest tests.test_database -v
"""

import unittest
from decimal import Decimal

from config.schema import StorageError
from database.dynamodb_client import DynamoStore, InMemoryStore
from reporting.health_summary import health_summary, resource_trend


def make_event(event_id, value, timestamp, metric="CPU",
               tenant="COMPANY_A", resource="EC2_001", unit="percentage"):
    return {"event_id": event_id, "tenant_id": tenant,
            "resource_id": resource, "metric_name": metric,
            "metric_value": value, "unit": unit, "timestamp": timestamp}


T1 = "2026-12-21T10:00:00.000000Z"
T2 = "2026-12-21T10:01:00.000000Z"
T3 = "2026-12-21T10:02:00.000000Z"
T4 = "2026-12-21T10:03:00.000000Z"


# ------------------------------------------------------------ fake DynamoDB

class FakeClientError(Exception):
    """Looks like botocore's ClientError (has .response)."""

    def __init__(self, code):
        super().__init__(f"An error occurred ({code})")
        self.response = {"Error": {"Code": code, "Message": code}}


class FakeTable:
    """Minimal DynamoDB Table: put_item, get_item, query. No scan."""

    def __init__(self, key_names, page_size=2):
        self.key_names = key_names
        self.items = {}
        self.page_size = page_size
        self.query_calls = []
        self.fail_with = None

    def _key(self, item):
        return tuple(item[name] for name in self.key_names)

    def put_item(self, Item, ConditionExpression=None):
        if self.fail_with:
            raise FakeClientError(self.fail_with)
        key = self._key(Item)
        if ConditionExpression == "attribute_not_exists(pk)" and key in self.items:
            raise FakeClientError("ConditionalCheckFailedException")
        self.items[key] = dict(Item)
        return {}

    def get_item(self, Key):
        if self.fail_with:
            raise FakeClientError(self.fail_with)
        item = self.items.get(self._key(Key))
        return {"Item": dict(item)} if item else {}

    def query(self, **kwargs):
        if self.fail_with:
            raise FakeClientError(self.fail_with)
        self.query_calls.append(kwargs)
        values = kwargs["ExpressionAttributeValues"]
        matches = []
        for item in self.items.values():
            if item["pk"] != values[":pk"]:
                continue
            if ":lo" in values and item["sk"] < values[":lo"]:
                continue
            if ":hi" in values and item["sk"] > values[":hi"]:
                continue
            matches.append(item)
        matches.sort(key=lambda item: item["sk"])
        start_key = kwargs.get("ExclusiveStartKey")
        if start_key:
            matches = [i for i in matches if i["sk"] > start_key["sk"]]
        page = matches[:self.page_size]
        more = len(matches) > self.page_size
        if ":m" in values:
            page_items = [i for i in page if i["metric_name"] == values[":m"]]
        else:
            page_items = page
        response = {"Items": [dict(i) for i in page_items]}
        if more:
            response["LastEvaluatedKey"] = {"pk": page[-1]["pk"],
                                            "sk": page[-1]["sk"]}
        return response


class FakeResource:
    def __init__(self):
        self.tables = {
            "TelemetryEvents": FakeTable(["pk", "sk"]),
            "ThresholdPolicies": FakeTable(["tenant_id", "metric_name"]),
        }

    def Table(self, name):
        return self.tables[name]


# ------------------------------------------------------------ shared tests

class StoreContractTests:
    """Run against both stores so they behave identically."""

    def make_store(self):
        raise NotImplementedError

    def setUp(self):
        self.store = self.make_store()

    def test_save_returns_true_then_false_for_duplicate(self):
        event = make_event("EVT_001", 95, T1)
        self.assertTrue(self.store.save_event(event))
        self.assertFalse(self.store.save_event(dict(event)))
        events = self.store.get_events("COMPANY_A", "EC2_001")
        self.assertEqual(len(events), 1)

    def test_same_timestamp_different_ids_do_not_overwrite(self):
        self.store.save_event(make_event("EVT_001", 95, T1, metric="CPU"))
        self.store.save_event(make_event("EVT_002", 50, T1, metric="MEMORY"))
        self.assertEqual(len(self.store.get_events("COMPANY_A", "EC2_001")), 2)

    def test_returned_event_has_exactly_seven_fields(self):
        event = make_event("EVT_001", 95, T1)
        self.store.save_event(event)
        self.assertEqual(self.store.get_events("COMPANY_A", "EC2_001"), [event])

    def test_tenant_cannot_read_other_tenants_resource(self):
        self.store.save_event(make_event("EVT_001", 95, T1))
        with self.assertRaises(ValueError):
            self.store.get_events("COMPANY_B", "EC2_001")

    def test_unknown_tenant_or_resource_raises(self):
        with self.assertRaises(ValueError):
            self.store.get_events("COMPANY_X", "EC2_001")
        with self.assertRaises(ValueError):
            self.store.get_events("COMPANY_A", "EC2_999")

    def test_save_event_rejects_wrong_owner(self):
        with self.assertRaises(ValueError):
            self.store.save_event(make_event("EVT_001", 1, T1,
                                             tenant="COMPANY_A",
                                             resource="EC2_003"))

    def test_save_event_rejects_missing_field(self):
        event = make_event("EVT_001", 1, T1)
        del event["unit"]
        with self.assertRaises(ValueError):
            self.store.save_event(event)

    def test_save_event_rejects_bad_numbers(self):
        for i, value in enumerate((float("nan"), float("inf"), True, "95")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.store.save_event(make_event(f"EVT_{i}", value, T1))
        self.assertEqual(self.store.get_events("COMPANY_A", "EC2_001"), [])

    def test_results_are_oldest_first(self):
        for event_id, ts in (("EVT_3", T3), ("EVT_1", T1), ("EVT_2", T2)):
            self.store.save_event(make_event(event_id, 10, ts))
        timestamps = [e["timestamp"]
                      for e in self.store.get_events("COMPANY_A", "EC2_001")]
        self.assertEqual(timestamps, [T1, T2, T3])

    def test_time_range_is_inclusive(self):
        for event_id, ts in (("EVT_1", T1), ("EVT_2", T2),
                             ("EVT_3", T3), ("EVT_4", T4)):
            self.store.save_event(make_event(event_id, 10, ts))
        got = self.store.get_events("COMPANY_A", "EC2_001", start=T2, end=T3)
        self.assertEqual([e["event_id"] for e in got], ["EVT_2", "EVT_3"])
        got = self.store.get_events("COMPANY_A", "EC2_001", start=T3)
        self.assertEqual([e["event_id"] for e in got], ["EVT_3", "EVT_4"])
        got = self.store.get_events("COMPANY_A", "EC2_001", end=T2)
        self.assertEqual([e["event_id"] for e in got], ["EVT_1", "EVT_2"])
        got = self.store.get_events("COMPANY_A", "EC2_001", start=T4, end=T1)
        self.assertEqual(got, [])

    def test_metric_filter(self):
        self.store.save_event(make_event("EVT_1", 10, T1, metric="CPU"))
        self.store.save_event(make_event("EVT_2", 20, T2, metric="MEMORY"))
        self.store.save_event(make_event("EVT_3", 30, T3, metric="CPU"))
        got = self.store.get_events("COMPANY_A", "EC2_001", metric_name="CPU")
        self.assertEqual([e["event_id"] for e in got], ["EVT_1", "EVT_3"])
        with self.assertRaises(ValueError):
            self.store.get_events("COMPANY_A", "EC2_001", metric_name="DISK")

    def test_policy_round_trip_and_missing(self):
        self.assertIsNone(self.store.get_policy("COMPANY_A", "CPU"))
        self.store.save_policy("COMPANY_A", "CPU", 60, 80)
        self.assertEqual(self.store.get_policy("COMPANY_A", "CPU"),
                         {"warning": 60, "critical": 80})
        self.assertIsNone(self.store.get_policy("COMPANY_B", "CPU"))

    def test_policy_validation(self):
        bad = [("COMPANY_A", "DISK", 1, 2),       # unknown metric
               ("COMPANY_A", "CPU", -1, 2),       # negative
               ("COMPANY_A", "CPU", 90, 90),      # warning == critical
               ("COMPANY_A", "CPU", 95, 90),      # warning > critical
               ("COMPANY_X", "CPU", 1, 2),        # unknown tenant
               ("COMPANY_A", "CPU", "1", 2),      # not a number
               ("COMPANY_A", "CPU", 1, float("inf"))]  # not finite
        for args in bad:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    self.store.save_policy(*args)


class InMemoryStoreTests(StoreContractTests, unittest.TestCase):
    def make_store(self):
        return InMemoryStore()


class DynamoStoreContractTests(StoreContractTests, unittest.TestCase):
    def make_store(self):
        return DynamoStore("ap-south-1", "TelemetryEvents",
                           "ThresholdPolicies", resource=FakeResource())


# ------------------------------------------------------------ DynamoDB-specific

class DynamoStoreSpecificTests(unittest.TestCase):
    def setUp(self):
        self.resource = FakeResource()
        self.events_table = self.resource.tables["TelemetryEvents"]
        self.policies_table = self.resource.tables["ThresholdPolicies"]
        self.store = DynamoStore("ap-south-1", "TelemetryEvents",
                                 "ThresholdPolicies", resource=self.resource)

    def test_keys_and_decimal_on_write(self):
        self.store.save_event(make_event("EVT_001", 95.5, T1))
        item = list(self.events_table.items.values())[0]
        self.assertEqual(item["pk"], "COMPANY_A#EC2_001")
        self.assertEqual(item["sk"], T1 + "#EVT_001")
        self.assertIsInstance(item["metric_value"], Decimal)
        self.assertEqual(item["metric_value"], Decimal("95.5"))

    def test_numbers_come_back_as_int_or_float(self):
        self.store.save_event(make_event("EVT_1", 95, T1))
        self.store.save_event(make_event("EVT_2", 12.25, T2))
        values = [e["metric_value"]
                  for e in self.store.get_events("COMPANY_A", "EC2_001")]
        self.assertEqual(values, [95, 12.25])
        self.assertIs(type(values[0]), int)
        self.assertIs(type(values[1]), float)

    def test_policy_decimal_conversion(self):
        self.store.save_policy("COMPANY_A", "RESPONSE_TIME", 500, 1500.5)
        item = list(self.policies_table.items.values())[0]
        self.assertIsInstance(item["warning"], Decimal)
        policy = self.store.get_policy("COMPANY_A", "RESPONSE_TIME")
        self.assertEqual(policy, {"warning": 500, "critical": 1500.5})
        self.assertIs(type(policy["warning"]), int)

    def test_duplicate_uses_conditional_write(self):
        event = make_event("EVT_001", 95, T1)
        self.assertTrue(self.store.save_event(event))
        self.assertFalse(self.store.save_event(event))
        self.assertEqual(len(self.events_table.items), 1)

    def test_query_follows_last_evaluated_key(self):
        for i in range(5):
            ts = f"2026-12-21T10:0{i}:00.000000Z"
            self.store.save_event(make_event(f"EVT_{i}", i, ts))
        got = self.store.get_events("COMPANY_A", "EC2_001")
        self.assertEqual([e["event_id"] for e in got],
                         [f"EVT_{i}" for i in range(5)])
        self.assertEqual(len(self.events_table.query_calls), 3)
        self.assertNotIn("ExclusiveStartKey", self.events_table.query_calls[0])
        self.assertIn("ExclusiveStartKey", self.events_table.query_calls[1])

    def test_end_bound_includes_event_id_suffix(self):
        self.store.save_event(make_event("EVT_001", 1, T2))
        self.store.get_events("COMPANY_A", "EC2_001", start=T1, end=T2)
        values = self.events_table.query_calls[-1]["ExpressionAttributeValues"]
        self.assertTrue(values[":hi"].startswith(T2 + "#"))
        self.assertGreater(values[":hi"], T2 + "#EVT_ZZZ")

    def test_aws_errors_become_storage_error(self):
        self.events_table.fail_with = "ProvisionedThroughputExceededException"
        self.policies_table.fail_with = "InternalServerError"
        with self.assertRaises(StorageError):
            self.store.save_event(make_event("EVT_001", 1, T1))
        with self.assertRaises(StorageError):
            self.store.get_events("COMPANY_A", "EC2_001")
        with self.assertRaises(StorageError):
            self.store.save_policy("COMPANY_A", "CPU", 1, 2)
        with self.assertRaises(StorageError):
            self.store.get_policy("COMPANY_A", "CPU")


# ------------------------------------------------------------ reporting

class HealthSummaryTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryStore()

    def test_example_from_contract(self):
        self.store.save_event(make_event("EVT_001", 95, "2026-12-21T10:30:00.000000Z"))
        self.assertEqual(health_summary(self.store, "COMPANY_A"), {
            "tenant_id": "COMPANY_A", "total_resources": 2,
            "healthy": 0, "warning": 0, "critical": 1, "no_data": 1,
            "warning_events": 0, "critical_events": 1,
            "resources": {
                "EC2_001": {"status": "critical", "latest": {"CPU": 95}},
                "EC2_002": {"status": "no_data", "latest": {}}}})

    def test_counts_and_status_use_latest_values(self):
        # EC2_001: CPU 95 (critical) then 50 -> latest healthy CPU,
        #          MEMORY 80 (warning) -> status warning
        self.store.save_event(make_event("E1", 95, T1, metric="CPU"))
        self.store.save_event(make_event("E2", 50, T2, metric="CPU"))
        self.store.save_event(make_event("E3", 80, T3, metric="MEMORY"))
        # EC2_002: CPU 40 -> healthy
        self.store.save_event(make_event("E4", 40, T1, resource="EC2_002"))
        result = health_summary(self.store, "COMPANY_A")
        self.assertEqual(result["warning_events"], 1)
        self.assertEqual(result["critical_events"], 1)
        self.assertEqual((result["healthy"], result["warning"],
                          result["critical"], result["no_data"]), (1, 1, 0, 0))
        self.assertEqual(result["resources"]["EC2_001"],
                         {"status": "warning", "latest": {"CPU": 50, "MEMORY": 80}})
        self.assertEqual(result["resources"]["EC2_002"]["status"], "healthy")

    def test_value_equal_to_threshold_is_not_breach(self):
        self.store.save_event(make_event("E1", 70, T1))   # == warning
        self.store.save_event(make_event("E2", 90, T1, resource="EC2_002"))  # == critical
        result = health_summary(self.store, "COMPANY_A")
        self.assertEqual(result["resources"]["EC2_001"]["status"], "healthy")
        self.assertEqual(result["resources"]["EC2_002"]["status"], "warning")
        self.assertEqual((result["warning_events"], result["critical_events"]), (1, 0))

    def test_tenant_policy_overrides_default(self):
        self.store.save_policy("COMPANY_A", "CPU", 30, 50)
        self.store.save_event(make_event("E1", 60, T1))
        result = health_summary(self.store, "COMPANY_A")
        self.assertEqual(result["resources"]["EC2_001"]["status"], "critical")
        self.assertEqual(result["critical_events"], 1)

    def test_time_window(self):
        self.store.save_event(make_event("E1", 95, T1))
        self.store.save_event(make_event("E2", 10, T3))
        result = health_summary(self.store, "COMPANY_A", start=T2, end=T4)
        self.assertEqual(result["critical_events"], 0)
        self.assertEqual(result["resources"]["EC2_001"],
                         {"status": "healthy", "latest": {"CPU": 10}})

    def test_other_tenants_data_not_counted(self):
        self.store.save_event(make_event("E1", 99, T1, tenant="COMPANY_B",
                                         resource="EC2_003"))
        result = health_summary(self.store, "COMPANY_A")
        self.assertEqual(result["no_data"], 2)
        self.assertEqual(result["critical_events"], 0)

    def test_unknown_tenant(self):
        with self.assertRaises(ValueError):
            health_summary(self.store, "COMPANY_X")

    def test_resource_trend_oldest_first(self):
        self.store.save_event(make_event("E3", 30, T3))
        self.store.save_event(make_event("E1", 10, T1))
        self.store.save_event(make_event("E2", 99, T2, metric="MEMORY"))
        self.assertEqual(
            resource_trend(self.store, "COMPANY_A", "EC2_001", "CPU"),
            [{"timestamp": T1, "metric_value": 10},
             {"timestamp": T3, "metric_value": 30}])
        self.assertEqual(
            resource_trend(self.store, "COMPANY_A", "EC2_001", "CPU",
                           start=T2, end=T3),
            [{"timestamp": T3, "metric_value": 30}])


if __name__ == "__main__":
    unittest.main()
