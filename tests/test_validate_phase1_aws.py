"""Safety checks for the read-only isolated AWS preflight utility."""
import argparse
import unittest
from unittest.mock import patch

from tools.validate_phase1_aws import main, validate_arguments


def args(**overrides):
    values = {
        "expected_account_id": "123456789012", "region": "ap-south-1",
        "events_table": "TelemetryEvents-test",
        "policies_table": "ThresholdPolicies-test",
        "incidents_table": "BankingIncidents-test",
        "institutions_table": "BankingInstitutions-test",
        "bank_a_topic": "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
        "bank_b_topic": "arn:aws:sns:ap-south-1:123456789012:BANK_B-test",
        "bank_c_topic": "arn:aws:sns:ap-south-1:123456789012:BANK_C-test",
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class ValidateAwsSafetyTests(unittest.TestCase):

    def test_default_mode_is_dry_run_without_importing_boto3(self):
        argv = [
            "--expected-account-id", "123456789012", "--region", "ap-south-1",
            "--events-table", "TelemetryEvents-test",
            "--policies-table", "ThresholdPolicies-test",
            "--incidents-table", "BankingIncidents-test",
            "--institutions-table", "BankingInstitutions-test",
            "--bank-a-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
            "--bank-b-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_B-test",
            "--bank-c-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_C-test",
        ]
        with patch.dict("sys.modules", {"boto3": None}):
            self.assertEqual(main(argv), 0)


    def test_live_mode_performs_only_read_only_calls(self):
        import sys
        from types import SimpleNamespace
        calls = []
        class Sts:
            def get_caller_identity(self):
                calls.append("sts.get_caller_identity")
                return {"Account": "123456789012"}
        class Dynamo:
            def describe_table(self, TableName):
                calls.append("dynamodb.describe_table")
                return {"Table": {"TableStatus": "ACTIVE", "TableArn": f"arn:aws:dynamodb:ap-south-1:123456789012:table/{TableName}"}}
        class Sns:
            def get_topic_attributes(self, TopicArn):
                calls.append("sns.get_topic_attributes")
                return {"Attributes": {"Owner": "123456789012"}}
        class Session:
            def __init__(self, region_name):
                self.region_name = region_name
            def client(self, name):
                return {"sts": Sts(), "dynamodb": Dynamo(), "sns": Sns()}[name]
        fake_boto3 = SimpleNamespace(Session=Session)
        argv = [
            "--expected-account-id", "123456789012", "--region", "ap-south-1",
            "--events-table", "TelemetryEvents-test",
            "--policies-table", "ThresholdPolicies-test",
            "--incidents-table", "BankingIncidents-test",
            "--institutions-table", "BankingInstitutions-test",
            "--bank-a-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
            "--bank-b-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_B-test",
            "--bank-c-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_C-test",
            "--run",
        ]
        with patch.dict(sys.modules, {"boto3": fake_boto3}):
            self.assertEqual(main(argv), 0)
        self.assertEqual(calls.count("dynamodb.describe_table"), 4)
        self.assertEqual(calls.count("sns.get_topic_attributes"), 3)
        self.assertNotIn("dynamodb.put_item", calls)
        self.assertNotIn("sns.publish", calls)

    def test_accepts_explicit_test_only_resource_names(self):
        self.assertTrue(validate_arguments(args()))

    def test_rejects_production_table_name(self):
        with self.assertRaisesRegex(ValueError, "end in '-test'"):
            validate_arguments(args(events_table="TelemetryEvents"))

    def test_rejects_production_topic_name(self):
        with self.assertRaisesRegex(ValueError, "end in '-test'"):
            validate_arguments(args(bank_a_topic="arn:aws:sns:ap-south-1:123456789012:prod-topic"))

    def test_rejects_invalid_account_id(self):
        with self.assertRaisesRegex(ValueError, "12-digit"):
            validate_arguments(args(expected_account_id="1234"))


    def test_rejects_bare_dash_test_name(self):
        with self.assertRaisesRegex(ValueError, "non-empty prefix"):
            validate_arguments(args(events_table="-test"))

    def test_dry_run_rejects_wrong_account_or_region_topic_arn(self):
        with self.assertRaisesRegex(ValueError, "matching expected account/region"):
            validate_arguments(args(bank_a_topic="arn:aws:sns:us-east-1:123456789012:BANK_A-test"))
        with self.assertRaisesRegex(ValueError, "matching expected account/region"):
            validate_arguments(args(bank_a_topic="arn:aws:sns:ap-south-1:999999999999:BANK_A-test"))

    def test_rejects_duplicate_table_or_topic_names(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            validate_arguments(args(policies_table="TelemetryEvents-test"))
        with self.assertRaisesRegex(ValueError, "distinct"):
            validate_arguments(args(bank_b_topic="arn:aws:sns:ap-south-1:123456789012:BANK_A-test"))

    def test_live_mode_rejects_missing_topic_owner(self):
        import sys
        from types import SimpleNamespace

        class Sts:
            def get_caller_identity(self):
                return {"Account": "123456789012"}

        class Dynamo:
            def describe_table(self, TableName):
                return {"Table": {"TableStatus": "ACTIVE", "TableArn": f"arn:aws:dynamodb:ap-south-1:123456789012:table/{TableName}"}}

        class Sns:
            def get_topic_attributes(self, TopicArn):
                return {"Attributes": {}}

        class Session:
            def __init__(self, region_name):
                self.region_name = region_name
            def client(self, name):
                return {"sts": Sts(), "dynamodb": Dynamo(), "sns": Sns()}[name]

        argv = [
            "--expected-account-id", "123456789012", "--region", "ap-south-1",
            "--events-table", "TelemetryEvents-test",
            "--policies-table", "ThresholdPolicies-test",
            "--incidents-table", "BankingIncidents-test",
            "--institutions-table", "BankingInstitutions-test",
            "--bank-a-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_A-test",
            "--bank-b-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_B-test",
            "--bank-c-topic", "arn:aws:sns:ap-south-1:123456789012:BANK_C-test",
            "--run",
        ]
        with patch.dict(sys.modules, {"boto3": SimpleNamespace(Session=Session)}):
            with self.assertRaises(SystemExit) as ctx:
                main(argv)
        self.assertIn("owner mismatch", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
