"""Read-only preflight for explicitly named isolated Phase 1 test resources.

This utility intentionally does not write to DynamoDB or publish to SNS. Full
lifecycle/concurrency tests must run against local fakes/moto; no AWS resource
is created, deleted, or modified by this script.
"""
import argparse
import re

TABLE_ARGS = ("events_table", "policies_table", "incidents_table", "institutions_table")
TENANTS = ("BANK_A", "BANK_B", "BANK_C")


def _safe_name(value, label):
    if not value or not value.endswith("-test") or len(value) <= len("-test"):
        raise ValueError(
            f"{label} must be explicitly supplied with a non-empty prefix and end in '-test'"
        )


def validate_arguments(args):
    if not re.fullmatch(r"\d{12}", args.expected_account_id or ""):
        raise ValueError("--expected-account-id must be a 12-digit AWS account ID")
    if not args.region or not re.fullmatch(r"[a-z0-9-]+", args.region):
        raise ValueError("--region is required")

    table_names = []
    for name in TABLE_ARGS:
        value = getattr(args, name)
        _safe_name(value, "--" + name.replace("_", "-"))
        table_names.append(value)
    if len(set(table_names)) != len(table_names):
        raise ValueError("Table names must be distinct for each isolated test table")

    topic_arns = []
    for tenant in TENANTS:
        label = "--" + tenant.lower().replace("_", "-") + "-topic"
        topic = getattr(args, tenant.lower() + "_topic")
        if not topic:
            raise ValueError(f"{label} must be a valid SNS topic ARN and end in '-test'")
        arn_parts = topic.split(":")
        if (
            len(arn_parts) != 6
            or arn_parts[0] != "arn"
            or arn_parts[1] != "aws"
            or arn_parts[2] != "sns"
            or arn_parts[3] != args.region
            or arn_parts[4] != args.expected_account_id
        ):
            raise ValueError(
                f"{label} must be a valid SNS ARN matching expected account/region: {topic}"
            )
        _safe_name(arn_parts[5], label)
        topic_arns.append(topic)
    if len(set(topic_arns)) != len(topic_arns):
        raise ValueError("SNS topic ARNs must be distinct for each banking tenant")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-account-id", required=True)
    parser.add_argument("--region", required=True)
    for name in TABLE_ARGS:
        parser.add_argument("--" + name.replace("_", "-"), required=True)
    for tenant in TENANTS:
        parser.add_argument("--" + tenant.lower().replace("_", "-") + "-topic", required=True,
                            help="full SNS topic ARN whose final name ends in -test")
    parser.add_argument("--run", action="store_true", help="perform read-only AWS identity/resource checks")
    args = parser.parse_args(argv)
    validate_arguments(args)
    print(f"Target account: {args.expected_account_id}; region: {args.region}")
    print("Resources: " + ", ".join(getattr(args, n) for n in TABLE_ARGS))
    print("Mode: " + ("READ-ONLY LIVE PREFLIGHT" if args.run else "DRY RUN (no AWS API calls)"))
    if not args.run:
        print("No AWS calls made. Add --run only after reviewing the target account and test resource names.")
        return 0

    import boto3
    session = boto3.Session(region_name=args.region)
    identity = session.client("sts").get_caller_identity()
    actual_account = identity.get("Account")
    if actual_account != args.expected_account_id:
        raise SystemExit(f"Refusing: current account {actual_account} != expected account {args.expected_account_id}")
    print(f"Verified AWS account: {actual_account}; region: {args.region}")
    dynamodb = session.client("dynamodb")
    for name in (getattr(args, n) for n in TABLE_ARGS):
        response = dynamodb.describe_table(TableName=name)
        table_arn = response["Table"].get("TableArn", "")
        arn_parts = table_arn.split(":")
        if len(arn_parts) < 6 or arn_parts[4] != args.expected_account_id or arn_parts[3] != args.region:
            raise SystemExit(f"Refusing: table {name} ARN does not match expected account/region: {table_arn}")
        print(f"DynamoDB table exists: {name} ({response['Table']['TableStatus']})")
    sns = session.client("sns")
    for tenant in TENANTS:
        arn = getattr(args, tenant.lower() + "_topic")
        arn_parts = arn.split(":")
        if len(arn_parts) != 6 or arn_parts[2] != "sns" or arn_parts[3] != args.region or arn_parts[4] != args.expected_account_id:
            raise SystemExit(f"Refusing: SNS topic ARN does not match expected account/region: {arn}")
        attributes = sns.get_topic_attributes(TopicArn=arn)
        owner = attributes.get("Attributes", {}).get("Owner")
        if owner != args.expected_account_id:
            raise SystemExit(f"Refusing: SNS topic owner mismatch for {arn}: owner={owner}")
        print(f"SNS topic exists: {arn}; owner={owner}")
    print("Read-only preflight passed. No AWS resources were created, deleted, or modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
