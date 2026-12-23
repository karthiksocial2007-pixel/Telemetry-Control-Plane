"""Unified data service layer for all 7 Phase 2 dashboard modules.

Health Aggregation Precedence (Service -> Institution -> System):
    CRITICAL (4) > UNAVAILABLE (3) > WARNING (2) > HEALTHY (1) > NO_DATA (0)

Rules:
1. Metric health tracks the chronologically latest non-None reading per
   (resource_id, service_name, metric_field) independently so a healthy reading
   for one metric (e.g., MEMORY) never masks a WARNING or CRITICAL state on
   another metric (e.g., CPU).
2. Active incidents (OPEN / ACKNOWLEDGED) can elevate aggregate health.
   RESOLVED incidents never elevate health and never suppress or mask a
   currently WARNING or CRITICAL metric reading.
3. Storage read failures are recorded explicitly and never converted into
   NO_DATA, HEALTHY, or zero incident/transaction counts. If one backend store
   fails while another reports CRITICAL, CRITICAL is preserved alongside an
   explicit ERROR data_status and sanitized storage_errors list.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pandas as pd

from config.banking_schema import (
    INSTITUTIONS,
    classify_value,
)
from dashboard.services.demo_store import (
    BACKEND_TO_DEMO_SERVICE,
    DEMO_MICROSERVICES,
    MICROSERVICE_BACKEND_MAP,
)


TIME_WINDOWS = {
    "Last 15 minutes": timedelta(minutes=15),
    "Last 1 hour": timedelta(hours=1),
    "Last 6 hours": timedelta(hours=6),
    "Last 24 hours": timedelta(hours=24),
    "Last 7 days": timedelta(days=7),
    "All": None,
}

# Explicit aggregation precedence: CRITICAL > UNAVAILABLE > WARNING > HEALTHY > NO_DATA
HEALTH_ORDER = {
    "NO_DATA": 0,
    "HEALTHY": 1,
    "WARNING": 2,
    "UNAVAILABLE": 3,
    "CRITICAL": 4,
}

# Service-specific Phase B threshold metric mapping for grouped dashboard fields
_SERVICE_LATENCY_METRIC = {
    "Transaction Processor": "TRANSACTION_LATENCY",
    "Transaction Service": "TRANSACTION_LATENCY",
    "Database Service": "DB_LATENCY",
}

_SERVICE_FAILURE_METRIC = {
    "Payment Gateway": "FAILED_REQUESTS",
    "Payment Service": "FAILED_REQUESTS",
    "Transaction Processor": "FAILED_TRANSACTIONS",
    "Transaction Service": "FAILED_TRANSACTIONS",
    "Banking API": "REQUEST_ERRORS",
    "Authentication Service": "AUTH_FAILURES",
    "Database Service": "CONNECTION_FAILURES",
}


def _sanitize_storage_error(source_label, tenant_id=None):
    """Return a safe user-facing error message without credentials or internals."""
    scope = f" for {tenant_id}" if tenant_id else ""
    return (
        f"Unable to read {source_label}{scope} from backend storage. "
        "Displayed status may be incomplete until storage connectivity recovers."
    )


def _to_float(val, default=None):
    if val is None:
        return default
    if isinstance(val, Decimal):
        return float(val)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_ts(ts):
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _window_cutoff(time_window):
    delta = TIME_WINDOWS.get(time_window)
    if delta is None:
        return None
    return datetime.now(timezone.utc) - delta


def _filter_by_window(records, time_window, ts_field="timestamp"):
    cutoff = _window_cutoff(time_window)
    if cutoff is None:
        return list(records)
    filtered = []
    for rec in records:
        dt = _parse_ts(rec.get(ts_field))
        if dt is not None and dt >= cutoff:
            filtered.append(rec)
    return filtered


def _safe_error_rate(failed, total):
    if not total or total <= 0:
        return 0.0
    return round((failed / total) * 100.0, 2)


def _combine_health(*levels):
    """Return the highest-precedence health status among the supplied levels."""
    best = "NO_DATA"
    for level in levels:
        if level in HEALTH_ORDER and HEALTH_ORDER[level] > HEALTH_ORDER[best]:
            best = level
    return best


def _dedupe_errors(errors):
    seen = []
    for err in errors:
        if err and err not in seen:
            seen.append(err)
    return seen


class BankingDataService:
    """Provides read/write aggregations for all 7 Phase 2 dashboard modules."""

    def __init__(
        self,
        telemetry_repo,
        alert_repo,
        institution_repo,
        mode="LIVE",
        demo_env=None,
    ):
        self.telemetry_repo = telemetry_repo
        self.alert_repo = alert_repo
        self.institution_repo = institution_repo
        self.mode = mode
        self.demo_env = demo_env
        self.last_storage_errors = []

    @property
    def is_demo(self):
        return self.mode == "DEMO"

    @property
    def data_source_label(self):
        return "SIMULATED" if self.is_demo else "LIVE_AWS"

    @property
    def had_storage_error(self):
        return bool(self.last_storage_errors)

    def _read_institutions(self):
        try:
            items = self.institution_repo.get_all_institutions() or []
            return sorted(items, key=lambda x: x.get("tenant_id", "")), None
        except Exception:
            return [], _sanitize_storage_error("banking institutions")

    def list_institutions(self):
        items, err = self._read_institutions()
        self.last_storage_errors = [err] if err else []
        return items

    def get_tenant_ids(self):
        items, err = self._read_institutions()
        self.last_storage_errors = [err] if err else []
        return [item["tenant_id"] for item in items if item.get("tenant_id")]

    def _read_telemetry_for_tenant(self, tenant_id, time_window="All"):
        try:
            records = self.telemetry_repo.get_telemetry_by_tenant(tenant_id) or []
            return _filter_by_window(records, time_window), None
        except Exception:
            return [], _sanitize_storage_error("telemetry records", tenant_id)

    def _get_telemetry_for_tenant(self, tenant_id, time_window="All"):
        records, err = self._read_telemetry_for_tenant(tenant_id, time_window=time_window)
        self.last_storage_errors = [err] if err else []
        return records

    def _read_incidents_for_tenant(self, tenant_id):
        try:
            return (self.alert_repo.get_incidents_by_tenant(tenant_id) or []), None
        except Exception:
            return [], _sanitize_storage_error("incident records", tenant_id)

    def _get_incidents_for_tenant(self, tenant_id):
        incidents, err = self._read_incidents_for_tenant(tenant_id)
        self.last_storage_errors = [err] if err else []
        return incidents

    def _get_transactions(self, tenant_filter="All", time_window="All"):
        if not self.is_demo or self.demo_env is None:
            return []
        txs = self.demo_env.transactions
        if tenant_filter and tenant_filter != "All":
            if isinstance(tenant_filter, (list, tuple, set)):
                txs = [t for t in txs if t["tenant_id"] in tenant_filter]
            else:
                txs = [t for t in txs if t["tenant_id"] == tenant_filter]
        return _filter_by_window(txs, time_window)

    def _evaluate_record_health(self, record):
        """Evaluate health of a single telemetry record across all present metrics."""
        service_name = record.get("service_name", "")
        worst = "HEALTHY"

        def bump(level):
            nonlocal worst
            if level in HEALTH_ORDER and HEALTH_ORDER[level] > HEALTH_ORDER[worst]:
                worst = level

        cpu = _to_float(record.get("cpu_usage"))
        if cpu is not None:
            sev = classify_value("CPU", cpu)
            if sev != "NORMAL":
                bump(sev)

        mem = _to_float(record.get("memory_usage"))
        if mem is not None:
            sev = classify_value("MEMORY", mem)
            if sev != "NORMAL":
                bump(sev)

        net = _to_float(record.get("network_usage"))
        if net is not None:
            sev = classify_value("NETWORK", net)
            if sev != "NORMAL":
                bump(sev)

        lat = _to_float(record.get("response_time_ms"))
        if lat is not None:
            lat_metric = _SERVICE_LATENCY_METRIC.get(service_name, "RESPONSE_TIME")
            sev = classify_value(lat_metric, lat)
            if sev != "NORMAL":
                bump(sev)

        avail = _to_float(record.get("availability"))
        if avail is not None:
            sev = classify_value("AVAILABILITY", avail)
            if sev != "NORMAL":
                bump(sev)

        failed = _to_float(record.get("failed_requests"))
        total = _to_float(record.get("total_requests"))
        if total is not None and total > 0 and failed is not None:
            er = _safe_error_rate(failed, total)
            if er >= 15.0:
                bump("CRITICAL")
            elif er >= 5.0:
                bump("WARNING")
        if failed is not None:
            fail_metric = _SERVICE_FAILURE_METRIC.get(service_name)
            if fail_metric:
                sev = classify_value(fail_metric, failed)
                if sev != "NORMAL":
                    bump(sev)
            elif total is None or total <= 0:
                if failed >= 50:
                    bump("CRITICAL")
                elif failed >= 15:
                    bump("WARNING")

        return worst

    def evaluate_records_health(self, records):
        """Evaluate aggregate metric health across a set of telemetry records.

        Tracks the chronologically latest non-None value independently for each
        (resource_id, service_name, metric_field) so a later normal reading for
        one metric (e.g., MEMORY) never hides a CRITICAL/WARNING state on
        another metric (e.g., CPU).
        """
        if not records:
            return "NO_DATA"

        # Group latest non-None reading per (resource_id, service_name, metric_field)
        tracked_fields = (
            "cpu_usage",
            "memory_usage",
            "network_usage",
            "response_time_ms",
            "availability",
            "failed_requests",
            "total_requests",
        )
        # Key: (resource_id, service_name) -> {field: (ts_sort_key, value)}
        latest_by_target = {}

        for idx, rec in enumerate(records):
            res_id = rec.get("resource_id") or rec.get("service_name") or "default"
            svc_name = rec.get("service_name") or "Unknown"
            target_key = (res_id, svc_name)
            ts_dt = _parse_ts(rec.get("timestamp"))
            ts_key = (ts_dt or datetime.min.replace(tzinfo=timezone.utc), idx)

            bucket = latest_by_target.setdefault(target_key, {})
            for field in tracked_fields:
                val = _to_float(rec.get(field))
                if val is None:
                    continue
                prev = bucket.get(field)
                if prev is None or ts_key >= prev[0]:
                    bucket[field] = (ts_key, val)

        if not any(latest_by_target.values()):
            # Records exist but none carried known metric values
            return "HEALTHY"

        worst = "HEALTHY"
        for (res_id, svc_name), fields_map in latest_by_target.items():
            if not fields_map:
                continue
            synthetic_latest = {"resource_id": res_id, "service_name": svc_name}
            for field, (_, val) in fields_map.items():
                synthetic_latest[field] = val
            level = self._evaluate_record_health(synthetic_latest)
            worst = _combine_health(worst, level)
        return worst

    def _compute_aggregate_health(
        self,
        events,
        active_incidents,
        telemetry_error=None,
        incident_error=None,
    ):
        """Combine metric health, active incident health, and storage availability.

        Precedence: CRITICAL > UNAVAILABLE > WARNING > HEALTHY > NO_DATA.
        Resolved incidents are excluded from active_incidents and never mask
        a currently CRITICAL or WARNING metric reading.
        """
        metric_health = "NO_DATA" if telemetry_error else self.evaluate_records_health(events)

        incident_health = "NO_DATA"
        if not incident_error:
            for inc in active_incidents:
                sev = str(inc.get("severity", "WARNING")).upper()
                if sev in ("WARNING", "CRITICAL"):
                    incident_health = _combine_health(incident_health, sev)

        observed = _combine_health(metric_health, incident_health)

        if telemetry_error or incident_error:
            # Never mask an already-observed CRITICAL condition, and never
            # misreport a storage failure as HEALTHY or NO_DATA.
            return _combine_health(observed, "UNAVAILABLE")

        return observed

    def get_institutions_overview(self, time_window="All", tenant_filter="All"):
        institutions, inst_err = self._read_institutions()
        all_errors = [inst_err] if inst_err else []

        if tenant_filter and tenant_filter != "All":
            allowed = set(tenant_filter) if isinstance(tenant_filter, (list, tuple, set)) else {tenant_filter}
            institutions = [i for i in institutions if i["tenant_id"] in allowed]

        rows = []
        for inst in institutions:
            tid = inst["tenant_id"]
            name = inst.get("institution_name", INSTITUTIONS.get(tid, tid))
            events, tel_err = self._read_telemetry_for_tenant(tid, time_window=time_window)
            incidents, inc_err = self._read_incidents_for_tenant(tid)
            row_errors = _dedupe_errors([tel_err, inc_err])
            all_errors.extend(row_errors)

            active_incidents = [
                i for i in incidents if i.get("status") in ("OPEN", "ACKNOWLEDGED")
            ]
            txs = self._get_transactions(tenant_filter=tid, time_window=time_window)

            health = self._compute_aggregate_health(
                events=events,
                active_incidents=active_incidents,
                telemetry_error=tel_err,
                incident_error=inc_err,
            )

            if tel_err:
                tx_total = None
                tx_ok = None
                tx_fail = None
                avg_lat = None
                avg_cpu = None
                avg_mem = None
                success_rate = None
                failure_rate = None
                last_ts = None
                tel_count = None
            else:
                tel_count = len(events)
                if self.is_demo and txs:
                    tx_total = len(txs)
                    tx_ok = sum(1 for t in txs if t["status"] == "SUCCESS")
                    tx_fail = tx_total - tx_ok
                    avg_lat = round(sum(float(t["latency_ms"]) for t in txs) / tx_total, 1)
                else:
                    tx_total = int(sum(_to_float(e.get("total_requests"), 0.0) for e in events))
                    tx_fail = int(sum(_to_float(e.get("failed_requests"), 0.0) for e in events))
                    tx_fail = min(tx_fail, tx_total) if tx_total > 0 else tx_fail
                    tx_ok = max(0, tx_total - tx_fail)
                    lats = [_to_float(e.get("response_time_ms")) for e in events if e.get("response_time_ms") is not None]
                    avg_lat = round(sum(lats) / len(lats), 1) if lats else None

                cpus = [_to_float(e.get("cpu_usage")) for e in events if e.get("cpu_usage") is not None]
                mems = [_to_float(e.get("memory_usage")) for e in events if e.get("memory_usage") is not None]
                avg_cpu = round(sum(cpus) / len(cpus), 1) if cpus else None
                avg_mem = round(sum(mems) / len(mems), 1) if mems else None

                success_rate = round((tx_ok / tx_total) * 100.0, 2) if tx_total > 0 else None
                failure_rate = round((tx_fail / tx_total) * 100.0, 2) if tx_total > 0 else None
                last_ts = max((e["timestamp"] for e in events), default=None)

            rows.append(
                {
                    "tenant_id": tid,
                    "institution_name": name,
                    "health_status": health,
                    "data_status": "ERROR" if row_errors else "OK",
                    "telemetry_available": tel_err is None,
                    "incidents_available": inc_err is None,
                    "storage_errors": row_errors,
                    "telemetry_records": tel_count,
                    "transaction_volume": tx_total,
                    "successful_transactions": tx_ok,
                    "failed_transactions": tx_fail,
                    "success_rate_pct": success_rate,
                    "failure_rate_pct": failure_rate,
                    "avg_latency_ms": avg_lat,
                    "cpu_utilization_pct": avg_cpu,
                    "memory_utilization_pct": avg_mem,
                    "active_incidents": None if inc_err else len(active_incidents),
                    "total_incidents": None if inc_err else len(incidents),
                    "last_telemetry_at": last_ts,
                    "data_source": self.data_source_label,
                }
            )

        self.last_storage_errors = _dedupe_errors(all_errors)
        return rows

    def get_executive_kpis(self, time_window="All", tenant_filter="All"):
        overview = self.get_institutions_overview(time_window=time_window, tenant_filter=tenant_filter)
        storage_errors = list(self.last_storage_errors)
        tel_unavailable = any(not r.get("telemetry_available", True) for r in overview)
        inc_unavailable = any(not r.get("incidents_available", True) for r in overview)
        has_error = bool(storage_errors)

        system_health = _combine_health(*(r["health_status"] for r in overview)) if overview else (
            "UNAVAILABLE" if has_error else "NO_DATA"
        )

        return {
            "system_health": system_health,
            "total_institutions": len(overview),
            "healthy_institutions": sum(1 for r in overview if r["health_status"] == "HEALTHY"),
            "warning_institutions": sum(1 for r in overview if r["health_status"] == "WARNING"),
            "critical_institutions": sum(1 for r in overview if r["health_status"] == "CRITICAL"),
            "no_data_institutions": sum(1 for r in overview if r["health_status"] == "NO_DATA"),
            "unavailable_institutions": sum(1 for r in overview if r["health_status"] == "UNAVAILABLE"),
            "total_transactions": None if tel_unavailable else sum(r["transaction_volume"] or 0 for r in overview),
            "successful_transactions": None if tel_unavailable else sum(r["successful_transactions"] or 0 for r in overview),
            "failed_transactions": None if tel_unavailable else sum(r["failed_transactions"] or 0 for r in overview),
            "active_incidents": None if inc_unavailable else sum(r["active_incidents"] or 0 for r in overview),
            "institutions": overview,
            "has_storage_error": has_error,
            "telemetry_unavailable": tel_unavailable,
            "incidents_unavailable": inc_unavailable,
            "storage_errors": storage_errors,
            "data_source": self.data_source_label,
        }

    def get_executive_timeseries(self, time_window="All", tenant_filter="All"):
        items, inst_err = self._read_institutions()
        errors = [inst_err] if inst_err else []
        tenants = [item["tenant_id"] for item in items if item.get("tenant_id")]
        if tenant_filter and tenant_filter != "All":
            allowed = set(tenant_filter) if isinstance(tenant_filter, (list, tuple, set)) else {tenant_filter}
            tenants = [t for t in tenants if t in allowed]

        all_events = []
        for tid in tenants:
            ev, tel_err = self._read_telemetry_for_tenant(tid, time_window=time_window)
            if tel_err:
                errors.append(tel_err)
            all_events.extend(ev)

        if all_events:
            tel_df = pd.DataFrame(all_events)
            tel_df["timestamp"] = pd.to_datetime(tel_df["timestamp"], format="mixed", utc=True)
            tel_df["bucket"] = tel_df["timestamp"].dt.floor("10min")
            for col in ("cpu_usage", "memory_usage", "response_time_ms", "failed_requests", "total_requests"):
                if col not in tel_df.columns:
                    tel_df[col] = None
            tel_df["error_rate_pct"] = tel_df.apply(
                lambda r: _safe_error_rate(_to_float(r.get("failed_requests"), 0.0), _to_float(r.get("total_requests"), 0.0))
                if _to_float(r.get("total_requests"), 0.0) > 0
                else (min(100.0, _to_float(r.get("failed_requests"), 0.0)) if r.get("failed_requests") is not None else None),
                axis=1,
            )
            tel_agg = (
                tel_df.groupby("bucket", as_index=False)
                .agg(
                    avg_cpu_pct=("cpu_usage", "mean"),
                    avg_memory_pct=("memory_usage", "mean"),
                    avg_latency_ms=("response_time_ms", "mean"),
                    avg_error_rate_pct=("error_rate_pct", "mean"),
                    total_requests=("total_requests", "sum"),
                    failed_requests=("failed_requests", "sum"),
                )
                .sort_values("bucket")
            )
        else:
            tel_agg = pd.DataFrame(
                columns=["bucket", "avg_cpu_pct", "avg_memory_pct", "avg_latency_ms", "avg_error_rate_pct", "total_requests", "failed_requests"]
            )

        txs = self._get_transactions(tenant_filter=tenant_filter, time_window=time_window)
        if txs:
            tx_df = pd.DataFrame(txs)
            tx_df["timestamp"] = pd.to_datetime(tx_df["timestamp"], format="mixed", utc=True)
            tx_df["bucket"] = tx_df["timestamp"].dt.floor("10min")
            tx_df["is_success"] = (tx_df["status"] == "SUCCESS").astype(int)
            tx_df["is_failed"] = (tx_df["status"] == "FAILED").astype(int)
            tx_agg = (
                tx_df.groupby("bucket", as_index=False)
                .agg(
                    total_transactions=("transaction_id", "count"),
                    successful_transactions=("is_success", "sum"),
                    failed_transactions=("is_failed", "sum"),
                    avg_tx_latency_ms=("latency_ms", "mean"),
                )
                .sort_values("bucket")
            )
            tx_agg["tx_error_rate_pct"] = tx_agg.apply(
                lambda r: _safe_error_rate(r["failed_transactions"], r["total_transactions"]),
                axis=1,
            )
        elif not tel_agg.empty:
            tx_agg = pd.DataFrame(
                {
                    "bucket": tel_agg["bucket"],
                    "total_transactions": tel_agg["total_requests"].fillna(0).astype(int),
                    "failed_transactions": tel_agg["failed_requests"].fillna(0).astype(int),
                    "avg_tx_latency_ms": tel_agg["avg_latency_ms"],
                    "tx_error_rate_pct": tel_agg["avg_error_rate_pct"].fillna(0.0),
                }
            )
            tx_agg["successful_transactions"] = (
                tx_agg["total_transactions"] - tx_agg["failed_transactions"]
            ).clip(lower=0)
        else:
            tx_agg = pd.DataFrame(
                columns=["bucket", "total_transactions", "successful_transactions", "failed_transactions", "avg_tx_latency_ms", "tx_error_rate_pct"]
            )

        deduped = _dedupe_errors(errors)
        self.last_storage_errors = deduped
        return {"telemetry": tel_agg, "transactions": tx_agg, "storage_errors": deduped}

    def get_microservice_snapshots(self, tenant_filter="All", service_filter="All", time_window="All"):
        items, inst_err = self._read_institutions()
        all_errors = [inst_err] if inst_err else []
        tenants = [item["tenant_id"] for item in items if item.get("tenant_id")]
        if tenant_filter and tenant_filter != "All":
            allowed = set(tenant_filter) if isinstance(tenant_filter, (list, tuple, set)) else {tenant_filter}
            tenants = [t for t in tenants if t in allowed]

        services = list(DEMO_MICROSERVICES)
        if service_filter and service_filter != "All":
            wanted = set(service_filter) if isinstance(service_filter, (list, tuple, set)) else {service_filter}
            services = [s for s in services if s in wanted]

        snapshots = []
        for tid in tenants:
            inst_events, tel_err = self._read_telemetry_for_tenant(tid, time_window=time_window)
            inst_incidents, inc_err = self._read_incidents_for_tenant(tid)
            snap_errors = _dedupe_errors([tel_err, inc_err])
            all_errors.extend(snap_errors)
            inst_txs = self._get_transactions(tenant_filter=tid, time_window=time_window)

            for svc_name in services:
                backend_key = MICROSERVICE_BACKEND_MAP.get(svc_name)
                if svc_name == "Account Service":
                    if self.is_demo and self.demo_env is not None:
                        svc_events = _filter_by_window(
                            [e for e in self.demo_env.account_service_telemetry if e["tenant_id"] == tid],
                            time_window,
                        )
                        is_simulated_adapter = True
                        backend_mapping = "Simulated Account Service Adapter (Demo Only)"
                    else:
                        svc_events = [e for e in inst_events if e.get("service_name") == "Banking API"]
                        is_simulated_adapter = False
                        backend_mapping = "Mapped to Phase B Banking API (Account Service not in live schema)"
                else:
                    display_lookup = {
                        "TRANSACTION_PROCESSOR": "Transaction Processor",
                        "PAYMENT_GATEWAY": "Payment Gateway",
                        "AUTHENTICATION_SERVICE": "Authentication Service",
                    }
                    expected_display = display_lookup.get(backend_key, svc_name)
                    svc_events = [e for e in inst_events if e.get("service_name") == expected_display]
                    is_simulated_adapter = self.is_demo
                    backend_mapping = f"Phase B {backend_key}"

                active_inc = [
                    i
                    for i in inst_incidents
                    if i.get("status") in ("OPEN", "ACKNOWLEDGED")
                    and (
                        i.get("service_name") == backend_key
                        or BACKEND_TO_DEMO_SERVICE.get(i.get("service_name")) == svc_name
                    )
                ]

                svc_tel_err = None if (svc_name == "Account Service" and self.is_demo) else tel_err
                health = self._compute_aggregate_health(
                    events=svc_events,
                    active_incidents=active_inc,
                    telemetry_error=svc_tel_err,
                    incident_error=inc_err,
                )

                if svc_tel_err:
                    cpu_val = None
                    mem_val = None
                    avg_lat = None
                    req_vol = None
                    fail_total = None
                    err_rate = None
                    last_seen = None
                else:
                    cpus = [_to_float(e.get("cpu_usage")) for e in svc_events if e.get("cpu_usage") is not None]
                    mems = [_to_float(e.get("memory_usage")) for e in svc_events if e.get("memory_usage") is not None]
                    lats = [_to_float(e.get("response_time_ms")) for e in svc_events if e.get("response_time_ms") is not None]
                    reqs = [_to_float(e.get("total_requests")) for e in svc_events if e.get("total_requests") is not None]
                    fails = [_to_float(e.get("failed_requests")) for e in svc_events if e.get("failed_requests") is not None]

                    svc_txs = [t for t in inst_txs if t.get("service_name") == svc_name]
                    req_vol_raw = int(sum(reqs)) if reqs else len(svc_txs)
                    fail_total = int(sum(fails)) if fails else sum(1 for t in svc_txs if t["status"] == "FAILED")
                    req_vol = req_vol_raw if (reqs or svc_txs) else (len(svc_events) if svc_events else 0)

                    if req_vol_raw > 0:
                        err_rate = _safe_error_rate(fail_total, req_vol_raw)
                    elif fail_total > 0 and svc_events:
                        err_rate = round(min(100.0, (fail_total / max(1, len(svc_events) * 100)) * 100.0), 2)
                    else:
                        err_rate = 0.0 if svc_events else None

                    cpu_val = round(cpus[-1], 1) if cpus else None
                    mem_val = round(mems[-1], 1) if mems else None
                    avg_lat = round(sum(lats) / len(lats), 1) if lats else None
                    last_seen = svc_events[-1]["timestamp"] if svc_events else None

                item_errors = _dedupe_errors([svc_tel_err, inc_err])
                snapshots.append(
                    {
                        "tenant_id": tid,
                        "institution_name": INSTITUTIONS.get(tid, tid),
                        "service_name": svc_name,
                        "backend_mapping": backend_mapping,
                        "is_simulated": is_simulated_adapter or self.is_demo,
                        "health_status": health,
                        "data_status": "ERROR" if item_errors else "OK",
                        "storage_errors": item_errors,
                        "cpu_pct": cpu_val,
                        "memory_pct": mem_val,
                        "request_volume": req_vol,
                        "failed_count": fail_total,
                        "error_rate_pct": err_rate,
                        "avg_latency_ms": avg_lat,
                        "active_incidents": None if inc_err else len(active_inc),
                        "recent_telemetry": svc_events[-20:],
                        "last_seen_at": last_seen,
                        "data_source": "SIMULATED" if (is_simulated_adapter or self.is_demo) else "LIVE_AWS",
                    }
                )

        self.last_storage_errors = _dedupe_errors(all_errors)
        return snapshots

    def get_analytics_dataset(self, tenant_filter="All", service_filter="All", time_window="All"):
        items, inst_err = self._read_institutions()
        errors = [inst_err] if inst_err else []
        tenants = [item["tenant_id"] for item in items if item.get("tenant_id")]
        if tenant_filter and tenant_filter != "All":
            allowed = set(tenant_filter) if isinstance(tenant_filter, (list, tuple, set)) else {tenant_filter}
            tenants = [t for t in tenants if t in allowed]

        rows = []
        for tid in tenants:
            events, tel_err = self._read_telemetry_for_tenant(tid, time_window=time_window)
            if tel_err:
                errors.append(tel_err)
            for ev in events:
                rec = dict(ev)
                rec["data_source"] = self.data_source_label
                rows.append(rec)
            if self.is_demo and self.demo_env is not None:
                acct = _filter_by_window(
                    [e for e in self.demo_env.account_service_telemetry if e["tenant_id"] == tid],
                    time_window,
                )
                rows.extend(acct)

        deduped = _dedupe_errors(errors)
        self.last_storage_errors = deduped

        if not rows:
            empty_df = pd.DataFrame(
                columns=[
                    "timestamp", "tenant_id", "service_name", "cpu_usage", "memory_usage",
                    "network_usage", "response_time_ms", "total_requests", "failed_requests",
                    "error_rate_pct", "availability", "anomaly_severity", "data_source",
                ]
            )
            empty_df.attrs["storage_errors"] = deduped
            return empty_df

        df = pd.DataFrame(rows)
        if service_filter and service_filter != "All":
            wanted = set(service_filter) if isinstance(service_filter, (list, tuple, set)) else {service_filter}
            df = df[df["service_name"].isin(wanted)]

        if df.empty:
            df.attrs["storage_errors"] = deduped
            return df

        df["timestamp"] = pd.to_datetime(df["timestamp"], format="mixed", utc=True)
        for col in ("cpu_usage", "memory_usage", "network_usage", "response_time_ms", "total_requests", "failed_requests", "availability"):
            if col not in df.columns:
                df[col] = None
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df["error_rate_pct"] = df.apply(
            lambda r: _safe_error_rate(r["failed_requests"], r["total_requests"])
            if pd.notna(r["total_requests"]) and r["total_requests"] > 0 and pd.notna(r["failed_requests"])
            else (min(100.0, float(r["failed_requests"])) if pd.notna(r["failed_requests"]) else 0.0),
            axis=1,
        )
        df["anomaly_severity"] = df.apply(lambda r: self._evaluate_record_health(r.to_dict()), axis=1)
        result_df = df.sort_values("timestamp").reset_index(drop=True)
        result_df.attrs["storage_errors"] = deduped
        return result_df

    @staticmethod
    def filter_incidents(incidents, severity_filter="All", status_filter="All", search_query=""):
        filtered = list(incidents)
        if severity_filter and severity_filter != "All":
            filtered = [i for i in filtered if i.get("severity") == severity_filter]
        if status_filter and status_filter != "All":
            filtered = [i for i in filtered if i.get("status") == status_filter]
        if search_query and search_query.strip():
            q = search_query.strip().lower()
            filtered = [
                i
                for i in filtered
                if q in str(i.get("incident_id", "")).lower()
                or q in str(i.get("description", "")).lower()
                or q in str(i.get("service_name", "")).lower()
            ]
        return filtered

    def get_incidents(self, tenant_filter="All", severity_filter="All", status_filter="All", search_query=""):
        items, inst_err = self._read_institutions()
        errors = [inst_err] if inst_err else []
        tenants = [item["tenant_id"] for item in items if item.get("tenant_id")]
        if tenant_filter and tenant_filter != "All":
            allowed = set(tenant_filter) if isinstance(tenant_filter, (list, tuple, set)) else {tenant_filter}
            tenants = [t for t in tenants if t in allowed]

        incidents = []
        for tid in tenants:
            tenant_incs, inc_err = self._read_incidents_for_tenant(tid)
            if inc_err:
                errors.append(inc_err)
            for inc in tenant_incs:
                item = dict(inc)
                item["data_source"] = self.data_source_label
                incidents.append(item)

        self.last_storage_errors = _dedupe_errors(errors)
        incidents = self.filter_incidents(
            incidents,
            severity_filter=severity_filter,
            status_filter=status_filter,
            search_query=search_query,
        )
        incidents.sort(
            key=lambda x: str(x.get("updated_at") or x.get("last_seen_at") or x.get("detected_at") or x.get("timestamp") or ""),
            reverse=True,
        )
        return incidents

    def update_incident_status(self, tenant_id, incident_id, new_status):
        return self.alert_repo.update_incident_status(
            incident_id, new_status, tenant_id=tenant_id
        )

    @staticmethod
    def filter_alerts(alerts, status_filter="All", severity_filter="All", search_query=""):
        filtered = list(alerts)
        if status_filter and status_filter != "All":
            filtered = [a for a in filtered if a["delivery_status"] == status_filter]
        if severity_filter and severity_filter != "All":
            filtered = [a for a in filtered if a["severity"] == severity_filter]
        if search_query and search_query.strip():
            q = search_query.strip().lower()
            filtered = [
                a
                for a in filtered
                if q in str(a["alert_id"]).lower()
                or q in str(a["incident_id"]).lower()
                or q in str(a.get("delivery_error") or "").lower()
            ]
        return filtered

    def get_alerts(self, tenant_filter="All", status_filter="All", severity_filter="All", search_query=""):
        incidents = self.get_incidents(tenant_filter=tenant_filter)
        alerts = []
        for inc in incidents:
            notif_status = inc.get("notification_status") or "NOT_RECORDED"
            alert_id = inc.get("notification_message_id") or f"ALRT-{inc['incident_id'][-10:]}"
            alerts.append(
                {
                    "alert_id": alert_id,
                    "tenant_id": inc.get("tenant_id"),
                    "institution_name": INSTITUTIONS.get(inc.get("tenant_id"), inc.get("tenant_id")),
                    "incident_id": inc.get("incident_id"),
                    "service_name": inc.get("service_name"),
                    "severity": inc.get("severity"),
                    "incident_status": inc.get("status"),
                    "delivery_status": notif_status,
                    "attempt_count": int(inc.get("notification_attempt_count", 0) or 0),
                    "notification_cycle": int(inc.get("notification_cycle", 1) or 1),
                    "last_attempt": (
                        inc.get("notification_sent_at")
                        or inc.get("notification_attempted_at")
                        or inc.get("notification_suppressed_at")
                        or inc.get("notification_gave_up_at")
                        or inc.get("detected_at")
                    ),
                    "next_retry": inc.get("notification_next_retry_at"),
                    "delivery_error": inc.get("notification_error"),
                    "retry_version": inc.get("notification_retry_version"),
                    "data_source": self.data_source_label,
                }
            )

        return self.filter_alerts(
            alerts,
            status_filter=status_filter,
            severity_filter=severity_filter,
            search_query=search_query,
        )

    def simulate_local_retry(self, tenant_id, incident_id, behavior="succeed"):
        if not self.is_demo or self.demo_env is None:
            raise RuntimeError("Local retry simulation is disabled in Live AWS mode.")

        now = datetime.now(timezone.utc)
        incidents, inc_err = self._read_incidents_for_tenant(tenant_id)
        if inc_err:
            self.last_storage_errors = [inc_err]
            return {"claimed": False, "reason": inc_err}
        inc = next((i for i in incidents if i.get("incident_id") == incident_id), None)
        if not inc:
            return {"claimed": False, "reason": "Incident not found."}
        if inc.get("notification_status") == "FAILED":
            self.alert_repo.update_incident_fields(
                tenant_id,
                incident_id,
                {"notification_next_retry_at": (now - timedelta(seconds=5)).isoformat()},
            )

        claim = self.alert_repo.claim_notification(tenant_id, incident_id, now=now)
        if not claim:
            return {"claimed": False, "reason": "Notification is not eligible for retry (already sent, active lease, or gave up)."}

        prev_behavior = self.demo_env.notifier.behavior
        try:
            self.demo_env.notifier.behavior = behavior
            result = self.demo_env.notifier.send(claim["incident"])
            updated = self.alert_repo.finish_notification(
                tenant_id,
                incident_id,
                claim["claim_id"],
                sent=bool(result.get("sent")),
                message_id=result.get("message_id"),
                error=result.get("error"),
                now=now,
            )
            return {"claimed": True, "result": result, "updated_incident": updated}
        finally:
            self.demo_env.notifier.behavior = prev_behavior
