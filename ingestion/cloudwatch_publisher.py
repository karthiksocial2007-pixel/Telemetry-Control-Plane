
"""
Publish banking telemetry metrics and operational logs to AWS CloudWatch.

Owner: Member 2

Public interface:
    publish(events) -> {"published": int, "error": str or None}

The function never raises exceptions.
"""

import json
from datetime import datetime, timezone

import boto3

from config.aws_config import load_aws_config


LOG_STREAM_NAME = "banking-telemetry-ingestion"

UNIT_MAPPING = {
    "percentage": "Percent",
    "milliseconds": "Milliseconds",
    "count": "Count",
}


def _parse_timestamp(timestamp):
    """Convert the shared UTC timestamp into a timezone-aware datetime."""
    value = datetime.strptime(
        timestamp,
        "%Y-%m-%dT%H:%M:%S.%fZ",
    )
    return value.replace(tzinfo=timezone.utc)


def _build_metric(event):
    """Convert one banking event into a CloudWatch metric datum."""

    metric = {
        "MetricName": event["metric_name"],
        "Dimensions": [
            {
                "Name": "TenantId",
                "Value": event["tenant_id"],
            },
            {
                "Name": "ServiceName",
                "Value": event["service_name"],
            },
            {
                "Name": "ResourceId",
                "Value": event["resource_id"],
            },
        ],
        "Timestamp": _parse_timestamp(event["timestamp"]),
        "Value": float(event["metric_value"]),
    }

    unit = UNIT_MAPPING.get(event["unit"])

    if unit:
        metric["Unit"] = unit

    return metric


def _prepare_log_event(event):
    """Convert an event into a CloudWatch operational log record."""

    timestamp = _parse_timestamp(event["timestamp"])

    return {
        "timestamp": int(timestamp.timestamp() * 1000),
        "message": json.dumps(event, sort_keys=True),
    }


def _ensure_log_stream(logs_client, log_group):
    """Create the log stream if it does not already exist."""

    try:
        logs_client.create_log_stream(
            logGroupName=log_group,
            logStreamName=LOG_STREAM_NAME,
        )

    except logs_client.exceptions.ResourceAlreadyExistsException:
        pass


def publish(
    events,
    cloudwatch_client=None,
    logs_client=None,
    config=None,
):
    """
    Publish banking events to CloudWatch.

    Optional clients and config allow tests to use mocks without AWS.

    Returns:
        {
            "published": number of metric events published,
            "error": error message or None
        }

    This function never raises an exception.
    """

    published = 0

    try:
        if not isinstance(events, list):
            raise ValueError("events must be a list")

        if not events:
            return {
                "published": 0,
                "error": None,
            }

        if config is None:
            config = load_aws_config()

        region = config["region"]
        namespace = config["cloudwatch_namespace"]
        log_group = config["cloudwatch_log_group"]

        if not namespace:
            raise ValueError("CloudWatch namespace is not configured")

        if not log_group:
            raise ValueError("CloudWatch log group is not configured")

        # Create AWS clients only when they were not supplied.
        if cloudwatch_client is None:
            cloudwatch_client = boto3.client(
                "cloudwatch",
                region_name=region,
            )

        if logs_client is None:
            logs_client = boto3.client(
                "logs",
                region_name=region,
            )

        metric_data = []
        log_events = []

        for event in events:
            metric_data.append(_build_metric(event))
            log_events.append(_prepare_log_event(event))

        # CloudWatch PutMetricData accepts at most 1000 metrics per call.
        for start in range(0, len(metric_data), 1000):
            batch = metric_data[start:start + 1000]

            cloudwatch_client.put_metric_data(
                Namespace=namespace,
                MetricData=batch,
            )

            published += len(batch)

        # Publish operational logs separately from metric data.
        _ensure_log_stream(logs_client, log_group)

        log_events.sort(key=lambda item: item["timestamp"])

        # CloudWatch PutLogEvents accepts at most 10,000 events per call.
        for start in range(0, len(log_events), 10000):
            batch = log_events[start:start + 10000]

            logs_client.put_log_events(
                logGroupName=log_group,
                logStreamName=LOG_STREAM_NAME,
                logEvents=batch,
            )

        return {
            "published": published,
            "error": None,
        }

    except Exception as error:
        return {
            "published": published,
            "error": str(error),
        }
