"""AWS settings for Phase B banking monitoring."""

import json
import os

from config.banking_schema import TENANTS

DEFAULT_SETTINGS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "settings.json"
)


def load_aws_config(settings_path=None, environ=None):
    """Load AWS settings and tenant-specific SNS topic ARNs."""

    environ = os.environ if environ is None else environ

    with open(settings_path or DEFAULT_SETTINGS_PATH, encoding="utf-8") as file:
        settings = json.load(file)

    configured_topics = settings.get("sns_topic_arns", {})

    sns_topic_arns = {
        tenant: (
            environ.get("SNS_TOPIC_" + tenant)
            or configured_topics.get(tenant)
            or None
        )
        for tenant in TENANTS
    }

    return {
        "region": settings.get("region", "ap-south-1"),
        "events_table": settings.get("events_table"),
        "policies_table": settings.get("policies_table"),
        "alerts_table": settings.get("alerts_table"),
        "institutions_table": settings.get("institutions_table"),
        "cloudwatch_namespace": settings.get("cloudwatch_namespace"),
        "cloudwatch_log_group": settings.get("cloudwatch_log_group"),
        "sns_topic_arns": sns_topic_arns,
    }


def missing_topics(config):
    """Return tenants without configured SNS topic ARNs."""
    return [
        tenant
        for tenant, arn in config["sns_topic_arns"].items()
        if not arn
    ]
