# AWS deployment

Status: no AWS resources have been created from this repository. Update the
table below as the team deploys. Region: `ap-south-1`. Use individual logins with
MFA. Never use or share the root account and never store access keys on EC2 or in Git.

| Step | Owner | Status |
|---|---|---|
| Budget alert | Member 1 | Not started |
| DynamoDB tables (Phase A) | Member 1 and 3 | Not started |
| SNS topics and confirmed email subscriptions | Member 1 and 4 | Not started |
| IAM role for EC2 | Member 1 | Not started |
| EC2 instance and test run | Member 1 | Not started |
| CloudWatch namespace, log group, alarms | Member 1 and 4 | Not started |
| Dashboard hosting | Member 1 and 3 | Not started |

## Phase A resources
- Tables `TelemetryEvents` (`pk`, `sk`) and `ThresholdPolicies` (`tenant_id`, `metric_name`),
  all String keys, on-demand capacity.
- SNS topics `telemetry-company-a`, `-b`, `-c`, each with a confirmed email subscription.
- IAM policy from `security/ec2_role_policy.json`, attached to a role for EC2.
- EC2: Ubuntu, a Free Tier eligible type, the role attached, SSH only through
  EC2 Instance Connect.

Run on EC2:

    git clone <repository>
    cd Telemetry-Control-Plane
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    export SNS_TOPIC_COMPANY_A=... SNS_TOPIC_COMPANY_B=... SNS_TOPIC_COMPANY_C=...
    python -m unittest discover -s tests
    python main.py --backend aws --count 10 --scenario high

## Phase B additions (planned)
- Banking SNS topics `banking-bank-a`, `-b`, `-c` (variables `SNS_TOPIC_BANK_A`, `_B`, `_C`).
- Incident table (see `docs/database_design.md`).
- CloudWatch: custom metric namespace `BankingMonitoring`, log group
  `/banking-monitoring/app`, alarms owned by Member 4. Update `security/iam_design.md` first.
- Dashboard on EC2 with the security group limited to your own IP.

## Cost
CloudWatch custom metrics and alarms can cost money beyond the free allowance.
Keep the number of metrics small, set a budget alert, and stop EC2 when idle.
