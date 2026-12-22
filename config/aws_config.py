"""AWS settings for Phase B (owner: Member 1).

Pure configuration: no boto3 import, no AWS calls, no credentials.
Names come from config/settings.json; SNS topic ARNs come from environment
variables SNS_TOPIC_BANK_A, SNS_TOPIC_BANK_B and SNS_TOPIC_BANK_C.
Phase A's main.py still reads settings.json itself and may adopt this later.
"""
import json
import os

from config.banking_schema import TENANTS

DEFAULT_SETTINGS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "settings.json"
)


def load_aws_config(settings_path=None, environ=None):
    """Return the AWS settings as a dict. A missing topic ARN is None."""
    environ = os.environ if environ is None else environ
    with open(settings_path or DEFAULT_SETTINGS_PATH, encoding="utf-8") as file:
        settings = json.load(file)
    return {
        "region": settings.get("region", "ap-south-1"),
        "events_table": settings.get("events_table"),
        "policies_table": settings.get("policies_table"),
        "alerts_table": settings.get("alerts_table"),
        "institutions_table": settings.get("institutions_table"),
        "cloudwatch_namespace": settings.get("cloudwatch_namespace"),
        "cloudwatch_log_group": settings.get("cloudwatch_log_group"),
        "sns_topic_arns": {
            tenant: environ.get("SNS_TOPIC_" + tenant) or None for tenant in TENANTS
        },
    }


def missing_topics(config):
    """Return the tenants that have no SNS topic ARN configured."""
    return [t for t, arn in config["sns_topic_arns"].items() if not arn]
