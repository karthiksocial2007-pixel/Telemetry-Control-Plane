"""Interactive Banking Transaction Simulator (SIMULATION ONLY)."""

from datetime import datetime, timedelta, timezone
import random
import uuid

from config.banking_schema import (
    INSTITUTIONS,
    METRIC_CATALOGUE,
    RESOURCES,
    TENANTS,
    TIMESTAMP_FORMAT,
)
from ingestion.normalizer import normalize_event
from processing.banking_monitor import process_banking_events


TRANSACTION_TYPES = (
    "UPI Transfer",
    "Card Payment",
    "Wire Transfer",
    "ACH Settlement",
    "Bill Payment",
    "ATM Withdrawal",
)

SCENARIO_PROFILES = {
    "normal": {
        "label": "Normal Transactions",
        "description": "Healthy processing: low latency (80-280 ms), near-zero failures.",
        "fail_prob": 0.02,
        "latency_range": (80.0, 280.0),
        "cpu_range": (28.0, 52.0),
        "memory_range": (38.0, 58.0),
        "availability_range": (99.85, 99.99),
        "failure_reasons": ("Temporary client timeout",),
    },
    "elevated_errors": {
        "label": "Controlled Failure Scenario (Elevated Errors)",
        "description": "Triggers WARNING thresholds with elevated error rates (30-45%) and slow responses.",
        "fail_prob": 0.38,
        "latency_range": (650.0, 1280.0),
        "cpu_range": (72.0, 84.0),
        "memory_range": (76.0, 86.0),
        "availability_range": (99.10, 99.45),
        "failure_reasons": (
            "Downstream ledger timeout",
            "Payment gateway HTTP 502",
            "Fraud scoring latency exceeded",
        ),
    },
    "latency_spike": {
        "label": "Latency Spike Degradation",
        "description": "Triggers CRITICAL latency thresholds (1,600-2,600 ms) with moderate errors.",
        "fail_prob": 0.18,
        "latency_range": (1620.0, 2600.0),
        "cpu_range": (78.0, 89.0),
        "memory_range": (74.0, 85.0),
        "availability_range": (99.05, 99.48),
        "failure_reasons": (
            "Database lock contention",
            "Connection pool saturation",
            "Slow settlement acknowledgment",
        ),
    },
    "critical_outage": {
        "label": "Abnormal Traffic / Critical Outage",
        "description": "Triggers CRITICAL thresholds across latency, failed transactions, CPU, and availability.",
        "fail_prob": 0.72,
        "latency_range": (1850.0, 3400.0),
        "cpu_range": (92.0, 98.5),
        "memory_range": (91.0, 97.0),
        "availability_range": (96.50, 98.60),
        "failure_reasons": (
            "Core switch unreachable (503)",
            "Circuit breaker open",
            "Clearing house timeout",
            "Transaction queue overflow",
        ),
    },
}


def _find_resource(tenant_id, target_service):
    for res_id, svc in RESOURCES.get(tenant_id, {}).items():
        if svc == target_service:
            return res_id
    raise ValueError(f"No resource for {tenant_id} / {target_service}")


class TransactionSimulator:
    """Generates simulated banking transactions and bridges to Phase B monitoring."""

    def simulate_batch(
        self,
        tenant_id,
        transaction_type="UPI Transfer",
        amount=500.0,
        count=20,
        scenario="normal",
        seed=None,
    ):
        if tenant_id not in TENANTS:
            raise ValueError(f"Unsupported tenant_id: {tenant_id}")
        if transaction_type not in TRANSACTION_TYPES:
            raise ValueError(f"Unsupported transaction_type: {transaction_type}")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 500:
            raise ValueError("count must be an integer between 1 and 500")
        if amount <= 0:
            raise ValueError("amount must be greater than 0")
        if scenario not in SCENARIO_PROFILES:
            raise ValueError(f"Unknown scenario: {scenario}")

        profile = SCENARIO_PROFILES[scenario]
        rng = random.Random(seed) if seed is not None else random.Random()
        now = datetime.now(timezone.utc)

        target_display_service = (
            "Payment Service"
            if transaction_type in ("Card Payment", "Bill Payment")
            else "Transaction Service"
        )

        transactions = []
        for idx in range(count):
            ts_dt = now - timedelta(milliseconds=(count - 1 - idx) * 250)
            failed = rng.random() < profile["fail_prob"]
            lat_lo, lat_hi = profile["latency_range"]
            latency_ms = round(rng.uniform(lat_lo, lat_hi) * (1.15 if failed else 0.95), 1)
            tx_amount = round(amount if count == 1 else amount * rng.uniform(0.90, 1.10), 2)
            transactions.append(
                {
                    "transaction_id": f"SIM-TXN-{uuid.uuid4().hex[:10].upper()}",
                    "tenant_id": tenant_id,
                    "institution_name": INSTITUTIONS[tenant_id],
                    "transaction_type": transaction_type,
                    "service_name": target_display_service,
                    "amount": tx_amount,
                    "status": "FAILED" if failed else "SUCCESS",
                    "failure_reason": rng.choice(profile["failure_reasons"]) if failed else None,
                    "timestamp": ts_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "latency_ms": latency_ms,
                    "scenario": scenario,
                    "data_source": "SIMULATED",
                }
            )

        summary = self.summarize_transactions(transactions)
        return {"transactions": transactions, "summary": summary, "scenario": scenario}

    @staticmethod
    def summarize_transactions(transactions):
        total = len(transactions)
        if total == 0:
            return {
                "total_generated": 0,
                "successful": 0,
                "failed": 0,
                "success_rate_pct": 0.0,
                "failure_rate_pct": 0.0,
                "avg_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "total_amount": 0.0,
            }
        successful = sum(1 for t in transactions if t["status"] == "SUCCESS")
        failed = total - successful
        latencies = sorted(float(t["latency_ms"]) for t in transactions)
        p95_idx = min(total - 1, int(round(0.95 * (total - 1))))
        return {
            "total_generated": total,
            "successful": successful,
            "failed": failed,
            "success_rate_pct": round((successful / total) * 100.0, 2),
            "failure_rate_pct": round((failed / total) * 100.0, 2),
            "avg_latency_ms": round(sum(latencies) / total, 1),
            "p95_latency_ms": round(latencies[p95_idx], 1),
            "total_amount": round(sum(float(t["amount"]) for t in transactions), 2),
        }

    def build_telemetry_events(self, tenant_id, transactions, scenario="normal", seed=None):
        profile = SCENARIO_PROFILES.get(scenario, SCENARIO_PROFILES["normal"])
        rng = random.Random(seed) if seed is not None else random.Random()
        summary = self.summarize_transactions(transactions)
        ts_str = datetime.now(timezone.utc).strftime(TIMESTAMP_FORMAT)

        use_payment = any(t.get("service_name") == "Payment Service" for t in transactions)
        backend_service = "PAYMENT_GATEWAY" if use_payment else "TRANSACTION_PROCESSOR"
        resource_id = _find_resource(tenant_id, backend_service)

        cpu_val = round(rng.uniform(*profile["cpu_range"]), 1)
        mem_val = round(rng.uniform(*profile["memory_range"]), 1)
        avail_val = round(rng.uniform(*profile["availability_range"]), 2)

        failed_count = summary["failed"]
        if scenario == "critical_outage" and failed_count > 0:
            failed_metric_val = max(failed_count, 55 if backend_service == "TRANSACTION_PROCESSOR" else 105)
        elif scenario == "elevated_errors" and failed_count > 0:
            failed_metric_val = max(failed_count, 16 if backend_service == "TRANSACTION_PROCESSOR" else 26)
        else:
            failed_metric_val = failed_count

        if backend_service == "PAYMENT_GATEWAY":
            metric_values = {
                "RESPONSE_TIME": summary["avg_latency_ms"],
                "FAILED_REQUESTS": int(failed_metric_val),
                "REQUEST_VOLUME": max(int(summary["total_generated"]), 1),
                "AVAILABILITY": avail_val,
                "CPU": cpu_val,
                "MEMORY": mem_val,
            }
        else:
            metric_values = {
                "TRANSACTION_LATENCY": summary["avg_latency_ms"],
                "FAILED_TRANSACTIONS": int(failed_metric_val),
                "THROUGHPUT": round(max(1.0, summary["total_generated"] / 1.0), 2),
                "AVAILABILITY": avail_val,
                "CPU": cpu_val,
                "MEMORY": mem_val,
            }

        events = []
        for metric_name, val in metric_values.items():
            raw = {
                "event_id": f"EVT_{uuid.uuid4().hex[:16].upper()}",
                "tenant_id": tenant_id,
                "resource_id": resource_id,
                "service_name": backend_service,
                "metric_name": metric_name,
                "metric_value": val,
                "unit": METRIC_CATALOGUE[metric_name]["unit"],
                "timestamp": ts_str,
            }
            events.append(normalize_event(raw))
        return events

    def simulate_and_monitor(
        self,
        tenant_id,
        store,
        alert_repository,
        notifier,
        transaction_type="UPI Transfer",
        amount=500.0,
        count=20,
        scenario="normal",
        seed=None,
    ):
        batch = self.simulate_batch(
            tenant_id=tenant_id,
            transaction_type=transaction_type,
            amount=amount,
            count=count,
            scenario=scenario,
            seed=seed,
        )
        telemetry_events = self.build_telemetry_events(
            tenant_id=tenant_id,
            transactions=batch["transactions"],
            scenario=scenario,
            seed=seed,
        )
        monitoring_counts = process_banking_events(
            telemetry_events,
            store=store,
            alert_repository=alert_repository,
            notifier=notifier,
        )
        return {
            "transactions": batch["transactions"],
            "summary": batch["summary"],
            "scenario": scenario,
            "telemetry_events": telemetry_events,
            "monitoring_counts": monitoring_counts,
        }
