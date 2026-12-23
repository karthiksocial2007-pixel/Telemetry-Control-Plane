import time


class SnsClient:
    """Thin wrapper around a boto3-compatible SNS client with safe retries."""

    def __init__(self, topic_arns=None, client=None, region="ap-south-1", max_attempts=3):
        self.topic_arns = dict(topic_arns) if topic_arns else {}
        self.region = region
        self.max_attempts = max(1, int(max_attempts))
        self._client = client

    def _get_client(self):
        if self._client is not None:
            return self._client
        # Lazy import so unit tests never require AWS credentials or boto3 installed
        import boto3
        from botocore.config import Config

        if self.max_attempts == 1:
            # Phase B's durable retry state owns the retry budget: one
            # application attempt must be one SDK request.
            config = Config(retries={"mode": "standard", "total_max_attempts": 1})
            self._client = boto3.client("sns", region_name=self.region, config=config)
        else:
            # Preserve the legacy Phase A boto3 retry defaults unchanged.
            self._client = boto3.client("sns", region_name=self.region)
        return self._client

    def get_topic_arn(self, tenant_id):
        """Return the SNS topic ARN for a tenant, or None if missing (never falls back)."""
        return self.topic_arns.get(tenant_id)

    def publish(self, tenant_id, subject, message):
        """Publish a message to the tenant's SNS topic with exponential backoff retries.

        Returns {"sent": bool, "message_id": str | None, "error": str | None} and never raises.
        """
        topic_arn = self.get_topic_arn(tenant_id)
        if not topic_arn:
            return {
                "sent": False,
                "message_id": None,
                "error": f"Missing SNS topic ARN for tenant: {tenant_id}",
            }

        try:
            client = self._get_client()
        except Exception as exc:
            return {
                "sent": False,
                "message_id": None,
                "error": f"Failed to initialize SNS client: {exc}",
            }

        # An injected botocore client may have been created with its own
        # retry budget. Refuse to publish if that budget would multiply this
        # application's durable attempt count. Simple test doubles without
        # botocore metadata remain supported.
        client_config = getattr(getattr(client, "meta", None), "config", None)
        client_retries = getattr(client_config, "retries", {}) or {}
        sdk_attempts = client_retries.get("total_max_attempts")
        if client_config is not None and self.max_attempts == 1 and sdk_attempts != 1:
            return {
                "sent": False,
                "message_id": None,
                "error": (
                    "SNS client must use botocore total_max_attempts=1 "
                    "for Phase B notification delivery"
                ),
            }

        last_error = None
        for attempt in range(self.max_attempts):
            try:
                response = client.publish(
                    TopicArn=topic_arn,
                    Subject=subject,
                    Message=message,
                )
                message_id = response.get("MessageId") if isinstance(response, dict) else None
                return {
                    "sent": True,
                    "message_id": message_id or "unknown",
                    "error": None,
                }
            except Exception as exc:
                last_error = str(exc)
                if attempt < self.max_attempts - 1:
                    time.sleep(0.1 * (2 ** attempt))

        return {
            "sent": False,
            "message_id": None,
            "error": last_error or "publish failed",
        }
