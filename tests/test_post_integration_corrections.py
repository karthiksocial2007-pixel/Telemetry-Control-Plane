"""Regression tests for Post-Integration Corrections (Issues A, B, C, D) and Moto E2E."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import importlib
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest.mock import patch

from config.banking_schema import TIMESTAMP_FORMAT
from database.alert_repository import AlertRepository, IncidentConflict
from database.institution_repository import InstitutionRepository
from dashboard.components.charts import health_distribution_chart
from dashboard.services.data_service import BankingDataService
from dashboard.services.demo_store import InMemoryBankingStore
from processing.banking_monitor import process_banking_events
from tools.retry_notifications import run_once

ROOT = Path(__file__).resolve().parents[1]
BASE = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)

try:
    import streamlit as _REAL_ST  # noqa: F401
    from streamlit.testing.v1 import AppTest as _REAL_APPTEST  # noqa: F401
    HAS_REAL_STREAMLIT = True
except ImportError:
    HAS_REAL_STREAMLIT = False

try:
    import boto3 as _BOTO3  # noqa: F401
    from moto import mock_aws as _MOCK_AWS  # noqa: F401
    HAS_MOTO = True
except ImportError:
    HAS_MOTO = False


class _StopExec(Exception):
    pass


class _RerunExec(Exception):
    pass


class _DummyCtx:
    def __init__(self, parent):
        self._parent = parent

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __getattr__(self, name):
        return getattr(self._parent, name)


@contextmanager
def _use_streamlit_stub(fake_st):
    had_st = "streamlit" in sys.modules
    prev_st = sys.modules.get("streamlit")
    prev_shared = sys.modules.pop("dashboard.shared", None)
    dash_pkg = sys.modules.get("dashboard")
    had_dash_attr = dash_pkg is not None and hasattr(dash_pkg, "shared")
    prev_dash_attr = getattr(dash_pkg, "shared", None) if had_dash_attr else None
    sys.modules["streamlit"] = fake_st
    try:
        yield
    finally:
        sys.modules.pop("dashboard.shared", None)
        if prev_shared is not None:
            sys.modules["dashboard.shared"] = prev_shared
        dash_pkg = sys.modules.get("dashboard")
        if dash_pkg is not None:
            if had_dash_attr:
                setattr(dash_pkg, "shared", prev_dash_attr)
            elif hasattr(dash_pkg, "shared"):
                delattr(dash_pkg, "shared")
        if had_st:
            sys.modules["streamlit"] = prev_st
        else:
            sys.modules.pop("streamlit", None)


def _build_interactive_streamlit_stub():
    """Streamlit stub that models real widget `on_click` callback dispatch before rerun."""
    st_mod = types.ModuleType("streamlit")
    st_mod.session_state = {}
    st_mod.callbacks = {}  # key -> (fn, args, kwargs)
    st_mod.recorded = {
        "titles": [],
        "warnings": [],
        "infos": [],
        "errors": [],
        "successes": [],
        "metrics": [],
        "charts": [],
        "dataframes": [],
        "buttons": [],
    }

    def cache_resource(fn):
        fn.clear = lambda: None
        return fn

    st_mod.cache_resource = cache_resource
    st_mod.set_page_config = lambda **kw: None
    st_mod.stop = lambda: (_ for _ in ()).throw(_StopExec())
    st_mod.rerun = lambda: (_ for _ in ()).throw(_RerunExec())
    st_mod.title = lambda text, **kw: st_mod.recorded["titles"].append(str(text))
    st_mod.header = lambda text, **kw: None
    st_mod.subheader = lambda text, **kw: None
    st_mod.caption = lambda text, **kw: None
    st_mod.markdown = lambda text, **kw: None
    st_mod.write = lambda *a, **kw: None
    st_mod.divider = lambda: None
    st_mod.warning = lambda msg, **kw: st_mod.recorded["warnings"].append(str(msg))
    st_mod.info = lambda msg, **kw: st_mod.recorded["infos"].append(str(msg))
    st_mod.error = lambda msg, **kw: st_mod.recorded["errors"].append(str(msg))
    st_mod.success = lambda msg, **kw: st_mod.recorded["successes"].append(str(msg))
    st_mod.metric = lambda label, val, **kw: st_mod.recorded["metrics"].append((label, val))
    st_mod.plotly_chart = lambda fig, **kw: st_mod.recorded["charts"].append(fig)
    st_mod.line_chart = lambda data, **kw: st_mod.recorded["charts"].append(data)
    st_mod.dataframe = lambda df, **kw: st_mod.recorded["dataframes"].append(df)
    st_mod.download_button = lambda **kw: False
    st_mod.text_input = lambda label, value="", **kw: value
    st_mod.number_input = lambda label, value=0, **kw: value
    st_mod.slider = lambda label, min_value=0, max_value=100, value=10, **kw: value
    st_mod.checkbox = lambda label, value=False, **kw: value
    st_mod.selectbox = lambda label, options, index=0, **kw: list(options)[index] if options else None
    st_mod.radio = lambda label, options, index=0, **kw: list(options)[index] if options else None

    def button(label, key=None, on_click=None, args=(), kwargs=None, **kw):
        st_mod.recorded["buttons"].append((label, key))
        if key and on_click is not None:
            st_mod.callbacks[key] = (on_click, args or (), kwargs or {})
        return False

    def click_and_rerun(script_path, key):
        # Emulate real Streamlit: run registered on_click callback BEFORE rerunning script.
        st_mod.recorded["warnings"].clear()
        st_mod.recorded["errors"].clear()
        st_mod.recorded["buttons"].clear()
        if key in st_mod.callbacks:
            fn, args, kwargs = st_mod.callbacks[key]
            fn(*args, **kwargs)
        runpy.run_path(str(script_path), run_name="__main__")

    st_mod.button = button
    st_mod.click_and_rerun = click_and_rerun
    st_mod.columns = lambda spec: [_DummyCtx(st_mod) for _ in range(spec if isinstance(spec, int) else len(spec))]
    st_mod.tabs = lambda labels: [_DummyCtx(st_mod) for _ in labels]
    st_mod.expander = lambda label, **kw: _DummyCtx(st_mod)
    st_mod.container = lambda **kw: _DummyCtx(st_mod)
    st_mod.sidebar = _DummyCtx(st_mod)
    return st_mod


class _BrokenTelemetryRepo:
    def get_telemetry_by_tenant(self, tenant_id):
        raise RuntimeError(
            "An error occurred (AccessDenied) with " + "AWS_SECRET_" + "ACCESS_KEY=topsecret123 "
            "on arn:aws:dynamodb:ap-south-1:999988887777:table/TelemetryEvents"
        )


class _BrokenAlertRepo:
    def get_incidents_by_tenant(self, tenant_id):
        raise RuntimeError(
            "DynamoDB ProvisionedThroughputExceededException for account 999988887777"
        )


class IssueAStorageReadFailureTests(unittest.TestCase):
    """Issue A: Storage read failures must never look like empty data or zero incidents."""

    def setUp(self):
        self.fake_st = _build_interactive_streamlit_stub()
        self._ctx = _use_streamlit_stub(self.fake_st)
        self._ctx.__enter__()
        self.shared = importlib.import_module("dashboard.shared")

    def tearDown(self):
        self._ctx.__exit__(None, None, None)

    def test_both_telemetry_and_incident_read_failures_surface_unavailable_not_no_data(self):
        service = BankingDataService(
            _BrokenTelemetryRepo(),
            _BrokenAlertRepo(),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        kpis = service.get_executive_kpis()
        self.assertTrue(kpis["has_storage_error"])
        self.assertTrue(kpis["telemetry_unavailable"])
        self.assertTrue(kpis["incidents_unavailable"])
        self.assertEqual(kpis["system_health"], "UNAVAILABLE")
        self.assertEqual(kpis["unavailable_institutions"], 3)
        self.assertEqual(kpis["no_data_institutions"], 0)
        self.assertEqual(kpis["healthy_institutions"], 0)
        self.assertIsNone(kpis["active_incidents"])
        self.assertIsNone(kpis["total_transactions"])

        # User-facing errors must be sanitized (no credentials, ARNs, or account IDs)
        joined = " ".join(kpis["storage_errors"])
        self.assertIn("Unable to read", joined)
        self.assertNotIn("topsecret123", joined)
        self.assertNotIn("999988887777", joined)
        self.assertNotIn("AWS_SECRET_" + "ACCESS_KEY", joined)

        # Health distribution chart must reflect UNAVAILABLE explicitly
        fig = health_distribution_chart(kpis["institutions"])
        self.assertIn("Unavailable", list(fig.data[0].labels))

    def test_telemetry_only_failure_never_appears_healthy_or_no_data(self):
        service = BankingDataService(
            _BrokenTelemetryRepo(),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        rows = service.get_institutions_overview(tenant_filter="BANK_A")
        self.assertEqual(rows[0]["health_status"], "UNAVAILABLE")
        self.assertEqual(rows[0]["data_status"], "ERROR")
        self.assertFalse(rows[0]["telemetry_available"])
        self.assertTrue(rows[0]["incidents_available"])
        self.assertIsNone(rows[0]["transaction_volume"])

        df = service.get_analytics_dataset(tenant_filter="BANK_A")
        self.assertTrue(df.empty)
        self.assertTrue(service.had_storage_error)

    def test_incident_only_failure_never_reports_zero_incidents(self):
        store = InMemoryBankingStore()
        tel_repo = self.shared.DashboardTelemetryRepository(store)
        service = BankingDataService(
            tel_repo,
            _BrokenAlertRepo(),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        kpis = service.get_executive_kpis(tenant_filter="BANK_A")
        self.assertTrue(kpis["incidents_unavailable"])
        self.assertIsNone(kpis["active_incidents"])
        self.assertEqual(kpis["institutions"][0]["health_status"], "UNAVAILABLE")

        incidents = service.get_incidents(tenant_filter="BANK_A")
        self.assertEqual(incidents, [])
        self.assertTrue(service.had_storage_error)

        alerts = service.get_alerts(tenant_filter="BANK_A")
        self.assertEqual(alerts, [])
        self.assertTrue(service.had_storage_error)

    def test_successful_empty_reads_still_report_clean_no_data_and_zero_incidents(self):
        tel_repo = self.shared.DashboardTelemetryRepository(InMemoryBankingStore())
        service = BankingDataService(
            tel_repo,
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        kpis = service.get_executive_kpis()
        self.assertFalse(kpis["has_storage_error"])
        self.assertEqual(kpis["no_data_institutions"], 3)
        self.assertEqual(kpis["unavailable_institutions"], 0)
        self.assertEqual(kpis["active_incidents"], 0)
        self.assertEqual(kpis["total_transactions"], 0)
        self.assertEqual(kpis["system_health"], "NO_DATA")

    def test_dashboard_pages_display_explicit_error_when_storage_reads_fail(self):
        inst_repo = InstitutionRepository(table=None, seed_defaults=True)
        self.shared.get_repositories = lambda: (_BrokenTelemetryRepo(), _BrokenAlertRepo(), inst_repo)
        self.fake_st.session_state["phase2_data_mode"] = "LIVE"

        for page in (
            "dashboard/overview.py",
            "dashboard/pages/1_Institution_Monitoring.py",
            "dashboard/pages/3_Infrastructure_Monitoring.py",
            "dashboard/pages/4_Alert_Management.py",
            "dashboard/pages/5_Historical_Reports.py",
            "dashboard/pages/6_Alert_Center.py",
        ):
            with self.subTest(failing_page=page):
                self.fake_st.recorded["errors"].clear()
                self.fake_st.recorded["metrics"].clear()
                try:
                    runpy.run_path(str(ROOT / page), run_name="__main__")
                except _StopExec:
                    pass
                self.assertGreaterEqual(len(self.fake_st.recorded["errors"]), 1)
                joined = " ".join(self.fake_st.recorded["errors"])
                self.assertIn("Data Unavailable", joined)
                self.assertNotIn("topsecret123", joined)
                self.assertNotIn("999988887777", joined)


class IssueBAggregateHealthCalculationTests(unittest.TestCase):
    """Issue B: Aggregate health must never hide a critical metric behind another healthy metric."""

    def setUp(self):
        self.fake_st = _build_interactive_streamlit_stub()
        self._ctx = _use_streamlit_stub(self.fake_st)
        self._ctx.__enter__()
        self.shared = importlib.import_module("dashboard.shared")

    def tearDown(self):
        self._ctx.__exit__(None, None, None)

    def _make_event(self, event_id, tenant_id, resource_id, service_name, metric_name, value, unit, minute):
        ts = (BASE + timedelta(minutes=minute)).strftime(TIMESTAMP_FORMAT)
        return {
            "event_id": event_id,
            "tenant_id": tenant_id,
            "resource_id": resource_id,
            "service_name": service_name,
            "metric_name": metric_name,
            "metric_value": value,
            "unit": unit,
            "timestamp": ts,
        }

    def test_resolved_incident_and_later_normal_memory_do_not_hide_critical_cpu(self):
        """Exact reproduction of documented BANK_C probe."""
        store = InMemoryBankingStore()
        alert_repo = AlertRepository(table=None)
        inst_repo = InstitutionRepository(table=None, seed_defaults=True)

        # 1. CPU = 99 arrives -> CRITICAL incident created
        store.save_event(self._make_event("EVT_C1", "BANK_C", "API_003", "BANKING_API", "CPU", 99, "percentage", 1))
        alert_repo.save_incident({
            "incident_id": "INC_CPU_99",
            "tenant_id": "BANK_C",
            "resource_id": "API_003",
            "service_name": "BANKING_API",
            "metric_name": "CPU",
            "severity": "CRITICAL",
            "description": "CPU breach",
            "status": "OPEN",
        })
        # 2. Incident is resolved
        alert_repo.update_incident_status("INC_CPU_99", "RESOLVED", tenant_id="BANK_C")
        # 3. Later normal MEMORY = 10 arrives
        store.save_event(self._make_event("EVT_C2", "BANK_C", "API_003", "BANKING_API", "MEMORY", 10, "percentage", 2))

        tel_repo = self.shared.DashboardTelemetryRepository(store)
        service = BankingDataService(tel_repo, alert_repo, inst_repo, mode="LIVE")

        row = service.get_institutions_overview(tenant_filter="BANK_C")[0]
        self.assertEqual(row["health_status"], "CRITICAL")
        self.assertEqual(row["active_incidents"], 0)

        kpis = service.get_executive_kpis(tenant_filter="BANK_C")
        self.assertEqual(kpis["critical_institutions"], 1)
        self.assertEqual(kpis["healthy_institutions"], 0)
        self.assertEqual(kpis["system_health"], "CRITICAL")

        # Microservice snapshot for Account Service (mapped to BANKING_API in LIVE mode) must also stay CRITICAL
        snap = service.get_microservice_snapshots(tenant_filter="BANK_C", service_filter="Account Service")[0]
        self.assertEqual(snap["health_status"], "CRITICAL")

        # 4. Once a NEW normal CPU reading arrives at minute 3, health recovers to HEALTHY
        store.save_event(self._make_event("EVT_C3", "BANK_C", "API_003", "BANKING_API", "CPU", 35, "percentage", 3))
        row_recovered = service.get_institutions_overview(tenant_filter="BANK_C")[0]
        self.assertEqual(row_recovered["health_status"], "HEALTHY")

    def test_one_critical_and_one_healthy_metric(self):
        store = InMemoryBankingStore()
        store.save_event(self._make_event("EVT_1", "BANK_A", "PAYMENT_001", "PAYMENT_GATEWAY", "CPU", 95, "percentage", 1))
        store.save_event(self._make_event("EVT_2", "BANK_A", "PAYMENT_001", "PAYMENT_GATEWAY", "MEMORY", 30, "percentage", 2))
        service = BankingDataService(
            self.shared.DashboardTelemetryRepository(store),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        self.assertEqual(service.get_institutions_overview(tenant_filter="BANK_A")[0]["health_status"], "CRITICAL")

    def test_multiple_metrics_with_different_severities(self):
        store = InMemoryBankingStore()
        # WARNING on CPU (75 > 70), NORMAL on MEMORY (40)
        store.save_event(self._make_event("EVT_W1", "BANK_A", "TXN_001", "TRANSACTION_PROCESSOR", "CPU", 75, "percentage", 1))
        store.save_event(self._make_event("EVT_W2", "BANK_A", "TXN_001", "TRANSACTION_PROCESSOR", "MEMORY", 40, "percentage", 2))
        service = BankingDataService(
            self.shared.DashboardTelemetryRepository(store),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        self.assertEqual(service.get_institutions_overview(tenant_filter="BANK_A")[0]["health_status"], "WARNING")

        # Add CRITICAL on TRANSACTION_LATENCY (1600 > 1500), followed by NORMAL NETWORK (30)
        store.save_event(self._make_event("EVT_W3", "BANK_A", "TXN_001", "TRANSACTION_PROCESSOR", "TRANSACTION_LATENCY", 1600, "milliseconds", 3))
        store.save_event(self._make_event("EVT_W4", "BANK_A", "TXN_001", "TRANSACTION_PROCESSOR", "NETWORK", 30, "percentage", 4))
        self.assertEqual(service.get_institutions_overview(tenant_filter="BANK_A")[0]["health_status"], "CRITICAL")

    def test_all_metrics_healthy(self):
        store = InMemoryBankingStore()
        store.save_event(self._make_event("EVT_H1", "BANK_B", "API_002", "BANKING_API", "CPU", 40, "percentage", 1))
        store.save_event(self._make_event("EVT_H2", "BANK_B", "API_002", "BANKING_API", "MEMORY", 45, "percentage", 2))
        store.save_event(self._make_event("EVT_H3", "BANK_B", "API_002", "BANKING_API", "AVAILABILITY", 99.95, "percentage", 3))
        service = BankingDataService(
            self.shared.DashboardTelemetryRepository(store),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        self.assertEqual(service.get_institutions_overview(tenant_filter="BANK_B")[0]["health_status"], "HEALTHY")

    def test_missing_vs_unavailable_metric_data(self):
        empty_service = BankingDataService(
            self.shared.DashboardTelemetryRepository(InMemoryBankingStore()),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        self.assertEqual(empty_service.get_institutions_overview(tenant_filter="BANK_A")[0]["health_status"], "NO_DATA")

        broken_service = BankingDataService(
            _BrokenTelemetryRepo(),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
        )
        self.assertEqual(broken_service.get_institutions_overview(tenant_filter="BANK_A")[0]["health_status"], "UNAVAILABLE")


class IssueCStaleIncidentClickRaceTests(unittest.TestCase):
    """Issue C: Real stale-click race (resolved before click rerun) must warn, not drop silently."""

    def test_stale_click_after_concurrent_resolve_shows_warning_without_mocking_reads(self):
        fake_st = _build_interactive_streamlit_stub()
        repo = AlertRepository(table=None)
        repo.save_incident({
            "incident_id": "INC_RACE",
            "tenant_id": "BANK_A",
            "service_name": "BANKING_API",
            "severity": "CRITICAL",
            "description": "latency spike",
            "status": "OPEN",
            "notification_status": "SENT",
            "notification_retry_version": 1,
            "notification_attempt_count": 1,
            "notification_cycle": 1,
        })

        class _SingleInst:
            def get_all_institutions(self):
                return [{"tenant_id": "BANK_A", "institution_name": "ABC Bank"}]

        page_path = ROOT / "dashboard/pages/4_Alert_Management.py"
        with _use_streamlit_stub(fake_st):
            shared = importlib.import_module("dashboard.shared")
            shared.get_repositories = lambda: (None, repo, _SingleInst())

            # 1. Operator A loads page while INC_RACE is OPEN -> ack_INC_RACE button is rendered
            runpy.run_path(str(page_path), run_name="__main__")
            self.assertIn("ack_INC_RACE", fake_st.callbacks)
            self.assertEqual(fake_st.recorded["warnings"], [])

            # 2. Operator B resolves INC_RACE BEFORE Operator A clicks (NO mock on get_incidents_by_tenant!)
            repo.update_incident_status("INC_RACE", "RESOLVED", tenant_id="BANK_A")

            # 3. Operator A clicks stale ack_INC_RACE button -> on_click runs before rerun
            fake_st.click_and_rerun(page_path, "ack_INC_RACE")

            # 4. Warning is clearly shown, incident remains RESOLVED, no duplicate notification triggered
            self.assertEqual(len(fake_st.recorded["errors"]), 0)
            self.assertEqual(len(fake_st.recorded["warnings"]), 1)
            self.assertIn("already changed", fake_st.recorded["warnings"][0])
            current = repo.get_incidents_by_tenant("BANK_A")[0]
            self.assertEqual(current["status"], "RESOLVED")
            self.assertIsNone(current.get("acknowledged_at"))
            self.assertEqual(current["notification_attempt_count"], 1)

    @unittest.skipUnless(HAS_REAL_STREAMLIT, "Real streamlit not installed in this environment")
    def test_real_apptest_stale_click_race_shows_warning_without_mocking_reads(self):
        """Real Streamlit AppTest reproduction of the exact Operator A vs Operator B race."""
        from streamlit.testing.v1 import AppTest
        import dashboard.shared

        self.assertIs(dashboard.shared, sys.modules["dashboard.shared"])

        repo = AlertRepository(table=None)
        repo.save_incident({
            "incident_id": "INC_RACE_REAL",
            "tenant_id": "BANK_A",
            "service_name": "BANKING_API",
            "severity": "CRITICAL",
            "description": "real race test",
            "status": "OPEN",
        })

        class _SingleInst:
            def get_all_institutions(self):
                return [{"tenant_id": "BANK_A", "institution_name": "ABC Bank"}]

        page_path = ROOT / "dashboard/pages/4_Alert_Management.py"
        with patch.object(dashboard.shared, "get_repositories", return_value=(None, repo, _SingleInst())):
            page = AppTest.from_file(str(page_path), default_timeout=30).run()
            # Operator B resolves directly in repo (NO read mock!)
            repo.update_incident_status("INC_RACE_REAL", "RESOLVED", tenant_id="BANK_A")
            # Operator A clicks stale Acknowledge button
            page.button(key="ack_INC_RACE_REAL").click().run()

        self.assertEqual(len(page.exception), 0, msg=str(page.exception))
        self.assertGreaterEqual(len(page.warning), 1)
        self.assertIn("already changed", page.warning[0].value)
        current = repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(current["status"], "RESOLVED")
        self.assertIsNone(current.get("acknowledged_at"))


class IssueDRetryTimestampInMemoryTests(unittest.TestCase):
    """Issue D: Fresh per-incident timestamps in tools/retry_notifications.py (no boto3 required)."""

    def _seed_incident(self, repo, inc_id):
        repo.save_incident({
            "incident_id": inc_id,
            "tenant_id": "BANK_A",
            "service_name": "BANKING_API",
            "severity": "CRITICAL",
            "description": f"breach {inc_id}",
            "status": "OPEN",
            "notification_status": "PENDING",
            "notification_retry_version": 1,
            "notification_attempt_count": 0,
            "notification_cycle": 1,
        }, conditional=True)

    def test_batch_exceeding_120s_records_all_valid_claims_as_sent(self):
        repo = AlertRepository(table=None)
        for idx in range(1, 4):
            self._seed_incident(repo, f"INC_BATCH_{idx}")

        current = {"t": BASE}

        class SlowPerItemNotifier:
            def send(self, incident):
                # 50s per item -> 150s total batch duration (>120s claim lease),
                # but each individual claim finishes within its own 120s lease.
                current["t"] += timedelta(seconds=50)
                return {"sent": True, "message_id": f"m-{incident['incident_id']}", "error": None}

        counts = run_once(repo, notifier=SlowPerItemNotifier(), clock=lambda: current["t"])
        self.assertEqual(counts, {"claimed": 3, "sent": 3, "failed": 0, "gave_up": 0})
        for inc in repo.get_incidents_by_tenant("BANK_A"):
            self.assertEqual(inc["notification_status"], "SENT")

    def test_single_item_exceeding_120s_claim_expiry_is_still_rejected(self):
        repo = AlertRepository(table=None)
        self._seed_incident(repo, "INC_EXPIRE_1")
        self._seed_incident(repo, "INC_FRESH_2")

        current = {"t": BASE}
        seen_order = []

        class FirstStallsSecondSucceeds:
            def send(self, incident):
                seen_order.append(incident["incident_id"])
                # First item stalls 121s (>120s lease); second item takes 3s (<120s fresh lease).
                current["t"] += timedelta(seconds=121 if len(seen_order) == 1 else 3)
                return {"sent": True, "message_id": f"m-{incident['incident_id']}", "error": None}

        counts = run_once(repo, notifier=FirstStallsSecondSucceeds(), clock=lambda: current["t"])
        self.assertEqual(counts["claimed"], 2)
        self.assertEqual(counts["sent"], 1)
        by_id = {i["incident_id"]: i for i in repo.get_incidents_by_tenant("BANK_A")}
        # First item expired before finish -> remains SENDING (cannot silently bypass expiry check)
        self.assertEqual(by_id[seen_order[0]]["notification_status"], "SENDING")
        # Second item got a fresh claim at BASE+121s -> finishes cleanly at BASE+124s as SENT
        self.assertEqual(by_id[seen_order[1]]["notification_status"], "SENT")

    def test_failed_delivery_and_retry_schedule_use_fresh_timestamps(self):
        repo = AlertRepository(table=None)
        self._seed_incident(repo, "INC_FAIL_RETRY")
        current = {"t": BASE}

        class FailThenSucceed:
            def __init__(self):
                self.calls = 0

            def send(self, incident):
                self.calls += 1
                current["t"] += timedelta(seconds=30)
                if self.calls == 1:
                    return {"sent": False, "message_id": None, "error": "temporary sns failure"}
                return {"sent": True, "message_id": "msg-retry-ok", "error": None}

        notifier = FailThenSucceed()
        c1 = run_once(repo, notifier=notifier, clock=lambda: current["t"])
        self.assertEqual(c1, {"claimed": 1, "sent": 0, "failed": 1, "gave_up": 0})
        item = repo.get_incidents_by_tenant("BANK_A")[0]
        self.assertEqual(item["notification_status"], "FAILED")
        due = datetime.fromisoformat(item["notification_next_retry_at"])
        self.assertEqual(due, BASE + timedelta(seconds=90))  # finish at +30s + 60s delay

        # Too early (at +89s): must not re-claim
        current["t"] = BASE + timedelta(seconds=89)
        c_early = run_once(repo, notifier=notifier, clock=lambda: current["t"])
        self.assertEqual(c_early["claimed"], 0)

        # At due time (+90s): retries and succeeds once
        current["t"] = BASE + timedelta(seconds=90)
        c2 = run_once(repo, notifier=notifier, clock=lambda: current["t"])
        self.assertEqual(c2, {"claimed": 1, "sent": 1, "failed": 0, "gave_up": 0})
        self.assertEqual(repo.get_incidents_by_tenant("BANK_A")[0]["notification_status"], "SENT")

        # Subsequent run does not duplicate notification
        current["t"] += timedelta(minutes=10)
        c3 = run_once(repo, notifier=notifier, clock=lambda: current["t"])
        self.assertEqual(c3["claimed"], 0)
        self.assertEqual(notifier.calls, 2)


@unittest.skipUnless(HAS_MOTO, "moto/boto3 not installed in this environment")
class MotoEndToEndCorrectionTests(unittest.TestCase):
    """Full Moto (emulated DynamoDB + SNS) end-to-end verification suite."""

    def test_moto_end_to_end_pipeline_isolation_retry_and_stale_actions(self):
        import boto3
        from botocore.config import Config
        from moto import mock_aws
        from database.dynamodb_client import DynamoStore
        from notifications.sns_alerts import SnsNotifier

        with mock_aws():
            region = "ap-south-1"
            ddb = boto3.resource("dynamodb", region_name=region)
            sns = boto3.client(
                "sns",
                region_name=region,
                config=Config(retries={"mode": "standard", "total_max_attempts": 1}),
            )
            sqs = boto3.client("sqs", region_name=region)

            ddb.create_table(
                TableName="TelemetryEvents",
                KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
                AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            ddb.create_table(
                TableName="ThresholdPolicies",
                KeySchema=[{"AttributeName": "tenant_id", "KeyType": "HASH"}, {"AttributeName": "metric_name", "KeyType": "RANGE"}],
                AttributeDefinitions=[{"AttributeName": "tenant_id", "AttributeType": "S"}, {"AttributeName": "metric_name", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            ddb.create_table(
                TableName="BankingIncidents",
                KeySchema=[{"AttributeName": "tenant_id", "KeyType": "HASH"}, {"AttributeName": "incident_id", "KeyType": "RANGE"}],
                AttributeDefinitions=[{"AttributeName": "tenant_id", "AttributeType": "S"}, {"AttributeName": "incident_id", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            ddb.create_table(
                TableName="BankingInstitutions",
                KeySchema=[{"AttributeName": "tenant_id", "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": "tenant_id", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )

            topics, queues = {}, {}
            for bank in ("BANK_A", "BANK_B", "BANK_C"):
                arn = sns.create_topic(Name=f"{bank}-test")["TopicArn"]
                q_url = sqs.create_queue(QueueName=f"{bank}-q")["QueueUrl"]
                q_arn = sqs.get_queue_attributes(QueueUrl=q_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
                sns.subscribe(TopicArn=arn, Protocol="sqs", Endpoint=q_arn)
                topics[bank] = arn
                queues[bank] = q_url

            store = DynamoStore(region, "TelemetryEvents", "ThresholdPolicies", resource=ddb)
            alert_repo = AlertRepository(table=ddb.Table("BankingIncidents"))
            notifier = SnsNotifier(topic_arns=topics, client=sns, max_attempts=1)

            # 1. Incident creation (WARNING) + 2. Escalation (CRITICAL) + 3. Bank-specific SNS routing
            ev_warn = {
                "event_id": "EVT_M1", "tenant_id": "BANK_A", "resource_id": "API_001",
                "service_name": "BANKING_API", "metric_name": "CPU", "metric_value": 78,
                "unit": "percentage", "timestamp": "2026-12-23T10:00:00.000000Z",
            }
            ev_crit = {
                "event_id": "EVT_M2", "tenant_id": "BANK_A", "resource_id": "API_001",
                "service_name": "BANKING_API", "metric_name": "CPU", "metric_value": 96,
                "unit": "percentage", "timestamp": "2026-12-23T10:01:00.000000Z",
            }
            c = process_banking_events([ev_warn, ev_crit], store, alert_repo, notifier=notifier)
            self.assertEqual(c["incidents_created"], 1)
            self.assertEqual(c["escalations"], 1)
            self.assertEqual(c["notifications_sent"], 2)

            # Verify BANK_A received 2 messages, BANK_B and BANK_C received 0
            msgs_a = sqs.receive_message(QueueUrl=queues["BANK_A"], MaxNumberOfMessages=10).get("Messages", [])
            msgs_b = sqs.receive_message(QueueUrl=queues["BANK_B"], MaxNumberOfMessages=10).get("Messages", [])
            msgs_c = sqs.receive_message(QueueUrl=queues["BANK_C"], MaxNumberOfMessages=10).get("Messages", [])
            self.assertEqual(len(msgs_a), 2)
            self.assertEqual(len(msgs_b), 0)
            self.assertEqual(len(msgs_c), 0)

            inc_a = alert_repo.get_incidents_by_tenant("BANK_A")[0]

            # 4. Cross-tenant isolation
            with self.assertRaises(Exception):
                alert_repo.update_incident_status(inc_a["incident_id"], "ACKNOWLEDGED", tenant_id="BANK_B")

            # 5. Acknowledge & Resolve + 6. Concurrent/stale action refusal
            alert_repo.update_incident_status(inc_a["incident_id"], "ACKNOWLEDGED", tenant_id="BANK_A")
            alert_repo.update_incident_status(inc_a["incident_id"], "RESOLVED", tenant_id="BANK_A")
            with self.assertRaises(IncidentConflict):
                alert_repo.update_incident_status(inc_a["incident_id"], "ACKNOWLEDGED", tenant_id="BANK_A")

            # 7. Duplicate/replay prevention
            c_dup = process_banking_events([ev_crit], store, alert_repo, notifier=notifier)
            self.assertEqual(c_dup["incidents_created"], 0)
            self.assertEqual(c_dup["notifications_sent"], 0)

            # 8 & 9. Failed publish + retry tool delivery (with fresh timestamps) + no duplicate
            class _FailNotifier:
                def send(self, inc):
                    return {"sent": False, "message_id": None, "error": "simulated sns error"}

            ev_b = {
                "event_id": "EVT_M3", "tenant_id": "BANK_B", "resource_id": "API_002",
                "service_name": "BANKING_API", "metric_name": "CPU", "metric_value": 95,
                "unit": "percentage", "timestamp": "2026-12-23T10:05:00.000000Z",
            }
            process_banking_events([ev_b], store, alert_repo, notifier=_FailNotifier())
            inc_b = alert_repo.get_incidents_by_tenant("BANK_B")[0]
            self.assertEqual(inc_b["notification_status"], "FAILED")

            due = datetime.fromisoformat(inc_b["notification_next_retry_at"]) + timedelta(seconds=1)
            r_counts = run_once(alert_repo, notifier=notifier, clock=lambda: due)
            self.assertEqual(r_counts["sent"], 1)
            msgs_b2 = sqs.receive_message(QueueUrl=queues["BANK_B"], MaxNumberOfMessages=10).get("Messages", [])
            self.assertEqual(len(msgs_b2), 1)

            # Re-running retry tool does not duplicate
            r_again = run_once(alert_repo, notifier=notifier, clock=lambda: due + timedelta(minutes=5))
            self.assertEqual(r_again["claimed"], 0)


if __name__ == "__main__":
    unittest.main()
