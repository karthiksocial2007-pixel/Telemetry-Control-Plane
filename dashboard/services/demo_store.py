"""Safe, local-only demonstration backend for Phase 2 dashboard evaluation.

All records generated here are strictly in-memory, labeled as simulated, and
isolated from AWS DynamoDB and AWS SNS. No AWS API calls are ever performed.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random
import uuid

from config.banking_schema import (
    INSTITUTIONS,
    METRIC_CATALOGUE,
    RESOURCES,
    SERVICE_METRICS,
    TENANTS,
    TIMESTAMP_FORMAT,
)
from database.alert_repository import AlertRepository
from database.institution_repository import InstitutionRepository
from ingestion.normalizer import normalize_event
from processing.banking_monitor import process_banking_events


DEMO_MICROSERVICES = (
    "Transaction Service",
    "Payment Service",
    "Authentication Service",
    "Account Service",
)

MICROSERVICE_BACKEND_MAP = {
    "Transaction Service": "TRANSACTION_PROCESSOR",
    "Payment Service": "PAYMENT_GATEWAY",
    "Authentication Service": "AUTHENTICATION_SERVICE",
    "Account Service": None,
}

BACKEND_TO_DEMO_SERVICE = {
    "TRANSACTION_PROCESSOR": "Transaction Service",
    "PAYMENT_GATEWAY": "Payment Service",
    "AUTHENTICATION_SERVICE": "Authentication Service",
    "BANKING_API": "Account Service",
    "DATABASE_SERVICE": "Database Service",
}


class InMemoryBankingStore:
    """In-memory telemetry store implementing the Phase B DynamoStore contract."""

    def __init__(self):
        self._events = {}
        self._policies = {}

    def save_event(self, event):
        tenant_id = event["tenant_id"]
        resource_id = event["resource_id"]
        if tenant_id not in TENANTS:
            raise ValueError(f"Unknown banking tenant: {tenant_id}")
        if resource_id not in RESOURCES.get(tenant_id, {}):
            raise ValueError(
                f"Resource {resource_id} does not belong to tenant {tenant_id}"
            )
        key = (tenant_id, resource_id)
        sk = f"{event['timestamp']}#{event['event_id']}"
        partition = self._events.setdefault(key, {})
        if sk in partition:
            return False
        record = dict(event)
        val = record.get("metric_value")
        if isinstance(val, Decimal):
            record["metric_value"] = float(val)
        partition[sk] = record
        return True

    def get_events(self, tenant_id, resource_id, start=None, end=None, metric_name=None):
        partition = self._events.get((tenant_id, resource_id), {})
        high = f"{end}#\uffff" if end is not None else None
        results = []
        for sk in sorted(partition):
            if start is not None and sk < start:
                continue
            if high is not None and sk > high:
                continue
            item = partition[sk]
            if metric_name is not None and item.get("metric_name") != metric_name:
                continue
            results.append(dict(item))
        return results

    def save_policy(self, tenant_id, metric_name, warning, critical):
        self._policies[(tenant_id, metric_name)] = {
            "warning": warning,
            "critical": critical,
        }

    def get_policy(self, tenant_id, metric_name):
        pol = self._policies.get((tenant_id, metric_name))
        return dict(pol) if pol else None


class LocalDemoNotifier:
    """Local-only notification sink compatible with processing.banking_monitor."""

    def __init__(self, behavior="succeed"):
        self.behavior = behavior
        self.delivery_log = []

    def send(self, alert):
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        incident_id = alert.get("incident_id", "N/A")
        tenant_id = alert.get("tenant_id", "UNKNOWN")

        if self.behavior == "suppress":
            res = {"sent": False, "message_id": None, "error": "suppressed"}
        elif self.behavior == "fail":
            res = {
                "sent": False,
                "message_id": None,
                "error": "Simulated SNS endpoint throttling (local demo mode)",
            }
        else:
            msg_id = f"SIM-SNS-{uuid.uuid4().hex[:12].upper()}"
            res = {"sent": True, "message_id": msg_id, "error": None}

        self.delivery_log.append(
            {
                "alert_id": res["message_id"] or f"SIM-ATTEMPT-{uuid.uuid4().hex[:8].upper()}",
                "tenant_id": tenant_id,
                "incident_id": incident_id,
                "service_name": alert.get("service_name", "Unknown"),
                "severity": alert.get("severity", "WARNING"),
                "sent": res["sent"],
                "error": res["error"],
                "timestamp": ts,
                "data_source": "SIMULATED",
            }
        )
        return res


class DemoEnvironment:
    """Self-contained local demonstration environment for Phase 2."""

    def __init__(self, seed=42):
        from dashboard.shared import DashboardTelemetryRepository

        self.seed = seed
        self.store = InMemoryBankingStore()
        self.telemetry_repo = DashboardTelemetryRepository(self.store)
        self.alert_repo = AlertRepository(table=None)
        self.institution_repo = InstitutionRepository(table=None, seed_defaults=True)
        self.notifier = LocalDemoNotifier(behavior="succeed")
        self.transactions = []
        self.account_service_telemetry = []
        self.last_refreshed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._populate(seed=seed)

    def _populate(self, seed=42):
        rng = random.Random(seed)
        now = datetime.now(timezone.utc).replace(microsecond=0)

        profiles = {
            "BANK_A": {"cpu": (32, 48), "mem": (40, 55), "net": (20, 38), "lat": (110, 240), "fail": (0, 3), "req": (950, 1400), "avail": (99.85, 99.99)},
            "BANK_B": {"cpu": (58, 76), "mem": (60, 74), "net": (42, 62), "lat": (320, 680), "fail": (4, 16), "req": (750, 1150), "avail": (99.30, 99.80)},
            "BANK_C": {"cpu": (68, 93), "mem": (66, 86), "net": (50, 76), "lat": (480, 1650), "fail": (8, 56), "req": (600, 980), "avail": (98.70, 99.60)},
        }

        seeded_events = []
        num_steps = 18
        for step in range(num_steps):
            ts_dt = now - timedelta(minutes=(num_steps - 1 - step) * 10)
            ts_str = ts_dt.strftime(TIMESTAMP_FORMAT)
            is_recent = step >= num_steps - 3

            for tenant_id in TENANTS:
                prof = profiles[tenant_id]
                for resource_id, service_name in RESOURCES[tenant_id].items():
                    metrics = SERVICE_METRICS[service_name]
                    for metric_name in metrics:
                        val = self._sample_metric(
                            rng, tenant_id, service_name, metric_name, prof, is_recent, step == num_steps - 1
                        )
                        raw_evt = {
                            "event_id": f"EVT_{uuid.UUID(int=rng.getrandbits(128)).hex[:16].upper()}",
                            "tenant_id": tenant_id,
                            "resource_id": resource_id,
                            "service_name": service_name,
                            "metric_name": metric_name,
                            "metric_value": val,
                            "unit": METRIC_CATALOGUE[metric_name]["unit"],
                            "timestamp": ts_str,
                        }
                        seeded_events.append(normalize_event(raw_evt))

                acct_cpu = round(rng.uniform(prof["cpu"][0] * 0.85, min(95.0, prof["cpu"][1] * 0.92)), 1)
                acct_mem = round(rng.uniform(prof["mem"][0] * 0.85, min(94.0, prof["mem"][1] * 0.94)), 1)
                acct_lat = round(rng.uniform(prof["lat"][0] * 0.7, prof["lat"][1] * 0.85), 1)
                acct_req = int(rng.uniform(prof["req"][0] * 0.6, prof["req"][1] * 0.8))
                acct_fail = int(rng.uniform(prof["fail"][0], max(1, prof["fail"][1] * 0.6)))
                self.account_service_telemetry.append(
                    {
                        "event_id": f"SIM_ACCT_{tenant_id}_{step:02d}",
                        "tenant_id": tenant_id,
                        "resource_id": f"ACCT_{tenant_id[-1]}",
                        "service_name": "Account Service",
                        "cpu_usage": acct_cpu,
                        "memory_usage": acct_mem,
                        "network_usage": round(rng.uniform(*prof["net"]), 1),
                        "response_time_ms": acct_lat,
                        "total_requests": acct_req,
                        "failed_requests": acct_fail,
                        "availability": round(rng.uniform(*prof["avail"]), 2),
                        "timestamp": ts_str,
                        "data_source": "SIMULATED",
                    }
                )

                tx_types = ("UPI Transfer", "Card Payment", "Wire Transfer", "ACH Settlement", "Bill Payment")
                tx_per_step = 4
                for tx_idx in range(tx_per_step):
                    tx_time = ts_dt + timedelta(seconds=tx_idx * 90)
                    fail_prob = 0.015 if tenant_id == "BANK_A" else (0.09 if tenant_id == "BANK_B" else 0.19)
                    if is_recent and tenant_id == "BANK_C":
                        fail_prob = 0.35
                    failed = rng.random() < fail_prob
                    tx_lat = round(
                        rng.uniform(prof["lat"][0], prof["lat"][1] * (1.35 if failed else 0.95)),
                        1,
                    )
                    tx_type = rng.choice(tx_types)
                    self.transactions.append(
                        {
                            "transaction_id": f"SIM-TXN-{uuid.UUID(int=rng.getrandbits(128)).hex[:10].upper()}",
                            "tenant_id": tenant_id,
                            "institution_name": INSTITUTIONS[tenant_id],
                            "transaction_type": tx_type,
                            "service_name": "Payment Service" if tx_type in ("Card Payment", "Bill Payment") else "Transaction Service",
                            "amount": round(rng.uniform(25.0, 12500.0), 2),
                            "status": "FAILED" if failed else "SUCCESS",
                            "failure_reason": rng.choice(["Upstream timeout", "Gateway 503", "Validation retry exhausted"]) if failed else None,
                            "timestamp": tx_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "latency_ms": tx_lat,
                            "scenario": "seeded_demo",
                            "data_source": "SIMULATED",
                        }
                    )

        self.notifier.behavior = "succeed"
        process_banking_events(seeded_events, self.store, self.alert_repo, notifier=self.notifier)

        bank_b_incidents = self.alert_repo.get_incidents_by_tenant("BANK_B")
        if bank_b_incidents:
            target = bank_b_incidents[0]
            retry_at = (now + timedelta(minutes=5)).isoformat()
            self.alert_repo.update_incident_fields(
                "BANK_B",
                target["incident_id"],
                {
                    "notification_status": "FAILED",
                    "notification_attempt_count": 2,
                    "notification_next_retry_at": retry_at,
                    "notification_error": "Simulated transient SNS 503 error (awaiting scheduled retry)",
                    "notification_attempted_at": now.isoformat(),
                },
            )
            if len(bank_b_incidents) > 1:
                sup = bank_b_incidents[1]
                self.alert_repo.update_incident_fields(
                    "BANK_B",
                    sup["incident_id"],
                    {
                        "notification_status": "SUPPRESSED",
                        "notification_suppressed_at": now.isoformat(),
                        "notification_error": "suppressed",
                    },
                )

        if len(bank_b_incidents) > 1:
            try:
                self.alert_repo.update_incident_status(
                    bank_b_incidents[1]["incident_id"],
                    "ACKNOWLEDGED",
                    tenant_id="BANK_B",
                )
            except Exception:
                pass

    @staticmethod
    def _sample_metric(rng, tenant_id, service_name, metric_name, prof, is_recent, is_latest):
        if metric_name == "CPU":
            if tenant_id == "BANK_C" and service_name == "TRANSACTION_PROCESSOR" and is_latest:
                return round(rng.uniform(91.5, 96.0), 1)
            if tenant_id == "BANK_B" and service_name == "PAYMENT_GATEWAY" and is_latest:
                return round(rng.uniform(73.0, 82.0), 1)
            return round(rng.uniform(prof["cpu"][0], min(68.0, prof["cpu"][1])), 1)
        if metric_name == "MEMORY":
            return round(rng.uniform(prof["mem"][0], min(74.0, prof["mem"][1])), 1)
        if metric_name == "NETWORK":
            return round(rng.uniform(prof["net"][0], min(72.0, prof["net"][1])), 1)
        if metric_name == "AVAILABILITY":
            if tenant_id == "BANK_C" and service_name == "TRANSACTION_PROCESSOR" and is_latest:
                return round(rng.uniform(98.5, 98.9), 2)
            return round(rng.uniform(max(99.55, prof["avail"][0]), prof["avail"][1]), 2)
        if metric_name == "RESPONSE_TIME":
            if tenant_id == "BANK_B" and service_name == "PAYMENT_GATEWAY" and is_recent:
                return round(rng.uniform(1150.0, 1550.0), 1)
            return round(rng.uniform(prof["lat"][0], min(750.0, prof["lat"][1])), 1)
        if metric_name == "TRANSACTION_LATENCY":
            if tenant_id == "BANK_C" and service_name == "TRANSACTION_PROCESSOR" and is_recent:
                return round(rng.uniform(1600.0, 2150.0), 1)
            return round(rng.uniform(prof["lat"][0], min(450.0, prof["lat"][1])), 1)
        if metric_name == "DB_LATENCY":
            if tenant_id == "BANK_C" and service_name == "DATABASE_SERVICE" and is_latest:
                return round(rng.uniform(140.0, 240.0), 1)
            return round(rng.uniform(22.0, 88.0), 1)
        if metric_name == "FAILED_TRANSACTIONS":
            if tenant_id == "BANK_C" and service_name == "TRANSACTION_PROCESSOR" and is_latest:
                return rng.randint(52, 68)
            return rng.randint(0, 8)
        if metric_name == "FAILED_REQUESTS":
            if tenant_id == "BANK_B" and service_name == "PAYMENT_GATEWAY" and is_latest:
                return rng.randint(24, 42)
            return rng.randint(0, 12)
        if metric_name == "REQUEST_ERRORS":
            return rng.randint(0, 14)
        if metric_name == "AUTH_FAILURES":
            if tenant_id == "BANK_B" and service_name == "AUTHENTICATION_SERVICE" and is_latest:
                return rng.randint(18, 28)
            return rng.randint(0, 10)
        if metric_name == "CONNECTION_FAILURES":
            return rng.randint(0, 3)
        if metric_name == "REQUEST_VOLUME":
            return rng.randint(prof["req"][0], prof["req"][1])
        if metric_name == "THROUGHPUT":
            return round(rng.uniform(85.0, 260.0), 1)
        return 0
