"""Comprehensive Phase 2 Banking Telemetry Dashboard test suite.

Clearly separates:
- Pure service/component unit tests & headless Streamlit-stub page execution tests
- Optional real Streamlit AppTest verification (skipped transparently when streamlit is absent)
"""

import compileall
import importlib
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager


@contextmanager
def _use_streamlit_stub(fake_st):
    had_st = "streamlit" in sys.modules
    prev_st = sys.modules.get("streamlit")
    had_shared = "dashboard.shared" in sys.modules
    prev_shared = sys.modules.pop("dashboard.shared", None)
    dash_pkg = sys.modules.get("dashboard")
    had_dash_attr = dash_pkg is not None and hasattr(dash_pkg, "shared")
    prev_dash_attr = getattr(dash_pkg, "shared", None) if had_dash_attr else None
    sys.modules["streamlit"] = fake_st
    try:
        yield
    finally:
        sys.modules.pop("dashboard.shared", None)
        if had_shared:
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


from database.alert_repository import AlertRepository, IncidentConflict
from database.institution_repository import InstitutionRepository
from dashboard.components.alert_table import (
    format_alert_dataframe,
    format_incident_dataframe,
)
from dashboard.components.charts import (
    alert_status_chart,
    comparison_bar_chart,
    health_distribution_chart,
    metric_trend_chart,
    multi_series_trend_chart,
    success_vs_failed_chart,
    transaction_volume_chart,
)
from dashboard.components.metric_cards import format_metric_value, status_badge_html
from dashboard.services.data_service import BankingDataService
from dashboard.services.demo_store import (
    DEMO_MICROSERVICES,
    DemoEnvironment,
    InMemoryBankingStore,
    LocalDemoNotifier,
)
from dashboard.services.transaction_simulator import (
    SCENARIO_PROFILES,
    TRANSACTION_TYPES,
    TransactionSimulator,
)

ROOT = Path(__file__).resolve().parents[1]

try:
    import streamlit as _REAL_STREAMLIT  # noqa: F401
    from streamlit.testing.v1 import AppTest as _APP_TEST  # noqa: F401
    HAS_REAL_STREAMLIT = True
except ImportError:
    HAS_REAL_STREAMLIT = False

ALL_SEVEN_PAGES = (
    "dashboard/overview.py",
    "dashboard/pages/1_Institution_Monitoring.py",
    "dashboard/pages/2_Transaction_Monitoring.py",
    "dashboard/pages/3_Infrastructure_Monitoring.py",
    "dashboard/pages/4_Alert_Management.py",
    "dashboard/pages/5_Historical_Reports.py",
    "dashboard/pages/6_Alert_Center.py",
)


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


def _build_rich_streamlit_stub(click_keys=None):
    click_keys = set(click_keys or ())
    st_mod = types.ModuleType("streamlit")
    st_mod.session_state = {}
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
    st_mod.set_page_config = lambda **kwargs: None
    st_mod.Page = lambda path, title=None, icon=None: {"path": path, "title": title, "icon": icon}

    class _Nav:
        def __init__(self, pages):
            self.pages = pages

        def run(self):
            return self.pages

    st_mod.navigation = lambda pages: _Nav(pages)
    st_mod.stop = lambda: (_ for _ in ()).throw(_StopExec())
    st_mod.rerun = lambda: (_ for _ in ()).throw(_RerunExec())
    st_mod.title = lambda text, **kw: st_mod.recorded["titles"].append(str(text))
    st_mod.header = lambda text, **kw: None
    st_mod.subheader = lambda text, **kw: None
    st_mod.caption = lambda text, **kw: None
    st_mod.markdown = lambda text, **kw: None
    st_mod.write = lambda *args, **kw: None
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

    def selectbox(label, options, index=0, **kw):
        opts = list(options)
        return opts[index] if opts else None

    def radio(label, options, index=0, **kw):
        opts = list(options)
        return opts[index] if opts else None

    def button(label, key=None, **kw):
        st_mod.recorded["buttons"].append((label, key))
        return key in click_keys

    st_mod.selectbox = selectbox
    st_mod.radio = radio
    st_mod.button = button
    st_mod.columns = lambda spec: [_DummyCtx(st_mod) for _ in range(spec if isinstance(spec, int) else len(spec))]
    st_mod.tabs = lambda labels: [_DummyCtx(st_mod) for _ in labels]
    st_mod.expander = lambda label, **kw: _DummyCtx(st_mod)
    st_mod.container = lambda **kw: _DummyCtx(st_mod)
    st_mod.sidebar = _DummyCtx(st_mod)
    return st_mod


class Phase2CompilationAndImportTests(unittest.TestCase):
    def test_all_dashboard_and_core_modules_compile(self):
        ok = compileall.compile_dir(str(ROOT / "dashboard"), quiet=1, force=False)
        self.assertTrue(ok)

    def test_dashboard_shared_imports_without_boto3(self):
        fake_st = _build_rich_streamlit_stub()
        with _use_streamlit_stub(fake_st):
            sys.modules.pop("dashboard.shared", None)
            mod = importlib.import_module("dashboard.shared")
            self.assertTrue(hasattr(mod, "DashboardTelemetryRepository"))
            self.assertTrue(hasattr(mod, "resolve_dashboard_context"))
            sys.modules.pop("dashboard.shared", None)

    def test_pure_ui_formatters_work_without_streamlit(self):
        self.assertIn("NO TELEMETRY", status_badge_html("NO_DATA"))
        self.assertIn("CRITICAL", status_badge_html("CRITICAL"))
        self.assertEqual(format_metric_value(None), "N/A")
        self.assertEqual(format_metric_value(1250, decimals=0), "1,250")

    def test_streamlit_stub_restores_package_attribute_and_sys_modules_sync(self):
        """Ensure _use_streamlit_stub keeps dashboard.shared synchronized with sys.modules."""
        dash_pkg = importlib.import_module("dashboard")
        had_st = "streamlit" in sys.modules
        prev_st = sys.modules.get("streamlit")
        had_shared = "dashboard.shared" in sys.modules
        prev_shared = sys.modules.get("dashboard.shared")
        had_attr = hasattr(dash_pkg, "shared")
        prev_attr = getattr(dash_pkg, "shared", None) if had_attr else None

        try:
            # Case 1: Pre-existing streamlit & dashboard.shared must be restored identically
            sentinel_st = types.ModuleType("streamlit")
            sentinel_shared = types.ModuleType("dashboard.shared")
            sys.modules["streamlit"] = sentinel_st
            sys.modules["dashboard.shared"] = sentinel_shared
            setattr(dash_pkg, "shared", sentinel_shared)

            with _use_streamlit_stub(_build_rich_streamlit_stub()):
                stub_shared = importlib.import_module("dashboard.shared")
                self.assertIsNot(stub_shared, sentinel_shared)
                self.assertIs(getattr(dash_pkg, "shared", None), stub_shared)

            self.assertIs(sys.modules.get("streamlit"), sentinel_st)
            self.assertIs(sys.modules.get("dashboard.shared"), sentinel_shared)
            self.assertIs(getattr(dash_pkg, "shared", None), sentinel_shared)
            self.assertIs(getattr(dash_pkg, "shared"), sys.modules["dashboard.shared"])

            # Case 2: Originally absent dashboard.shared & streamlit must be removed cleanly
            sys.modules.pop("streamlit", None)
            sys.modules.pop("dashboard.shared", None)
            if hasattr(dash_pkg, "shared"):
                delattr(dash_pkg, "shared")

            with _use_streamlit_stub(_build_rich_streamlit_stub()):
                stub_shared = importlib.import_module("dashboard.shared")
                self.assertIs(getattr(dash_pkg, "shared", None), stub_shared)

            self.assertNotIn("streamlit", sys.modules)
            self.assertNotIn("dashboard.shared", sys.modules)
            self.assertFalse(hasattr(dash_pkg, "shared"))
        finally:
            if had_st:
                sys.modules["streamlit"] = prev_st
            else:
                sys.modules.pop("streamlit", None)
            if had_shared:
                sys.modules["dashboard.shared"] = prev_shared
            else:
                sys.modules.pop("dashboard.shared", None)
            if had_attr:
                setattr(dash_pkg, "shared", prev_attr)
            elif hasattr(dash_pkg, "shared"):
                delattr(dash_pkg, "shared")


class Phase2ExecutiveAndInstitutionTests(unittest.TestCase):
    def setUp(self):
        self.fake_st = _build_rich_streamlit_stub()
        self._ctx = _use_streamlit_stub(self.fake_st)
        self._ctx.__enter__()
        sys.modules.pop("dashboard.shared", None)
        self.demo_env = DemoEnvironment(seed=42)
        self.service = BankingDataService(
            self.demo_env.telemetry_repo,
            self.demo_env.alert_repo,
            self.demo_env.institution_repo,
            mode="DEMO",
            demo_env=self.demo_env,
        )

    def tearDown(self):
        sys.modules.pop("dashboard.shared", None)
        self._ctx.__exit__(None, None, None)

    def test_executive_kpis_cover_all_eight_metrics(self):
        kpis = self.service.get_executive_kpis(time_window="All", tenant_filter="All")
        self.assertEqual(kpis["total_institutions"], 3)
        self.assertEqual(
            kpis["healthy_institutions"]
            + kpis["warning_institutions"]
            + kpis["critical_institutions"]
            + kpis["no_data_institutions"],
            3,
        )
        self.assertGreater(kpis["total_transactions"], 0)
        self.assertEqual(
            kpis["successful_transactions"] + kpis["failed_transactions"],
            kpis["total_transactions"],
        )
        self.assertGreaterEqual(kpis["active_incidents"], 1)
        self.assertEqual(kpis["data_source"], "SIMULATED")

    def test_executive_timeseries_and_charts_render(self):
        series = self.service.get_executive_timeseries(time_window="All", tenant_filter="All")
        self.assertFalse(series["telemetry"].empty)
        self.assertFalse(series["transactions"].empty)

        kpis = self.service.get_executive_kpis()
        fig_health = health_distribution_chart(kpis["institutions"])
        fig_vol = transaction_volume_chart(series["transactions"])
        fig_sf = success_vs_failed_chart(series["transactions"])
        fig_cpu = metric_trend_chart(
            series["telemetry"], "bucket", "avg_cpu_pct", "CPU", warning_line=70, critical_line=90
        )
        self.assertGreater(len(fig_health.data), 0)
        self.assertGreater(len(fig_vol.data), 0)
        self.assertEqual(len(fig_sf.data), 2)
        self.assertGreater(len(fig_cpu.data), 0)

    def test_institution_filtering_and_no_data_distinction(self):
        bank_a = self.service.get_institutions_overview(tenant_filter="BANK_A")
        self.assertEqual(len(bank_a), 1)
        self.assertEqual(bank_a[0]["tenant_id"], "BANK_A")

        from dashboard.shared import DashboardTelemetryRepository

        empty_service = BankingDataService(
            DashboardTelemetryRepository(InMemoryBankingStore()),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
            demo_env=None,
        )
        rows = empty_service.get_institutions_overview()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["health_status"], "NO_DATA")
            self.assertEqual(row["transaction_volume"], 0)
            self.assertIsNone(row["avg_latency_ms"])
            self.assertEqual(row["data_source"], "LIVE_AWS")


class Phase2MicroserviceAndAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.fake_st = _build_rich_streamlit_stub()
        self._ctx = _use_streamlit_stub(self.fake_st)
        self._ctx.__enter__()
        sys.modules.pop("dashboard.shared", None)
        self.demo_env = DemoEnvironment(seed=42)
        self.service = BankingDataService(
            self.demo_env.telemetry_repo,
            self.demo_env.alert_repo,
            self.demo_env.institution_repo,
            mode="DEMO",
            demo_env=self.demo_env,
        )

    def tearDown(self):
        sys.modules.pop("dashboard.shared", None)
        self._ctx.__exit__(None, None, None)

    def test_all_four_demonstration_microservices_present_and_filterable(self):
        snaps = self.service.get_microservice_snapshots(tenant_filter="BANK_A")
        names = [s["service_name"] for s in snaps]
        self.assertEqual(names, list(DEMO_MICROSERVICES))
        for snap in snaps:
            self.assertTrue(snap["is_simulated"])
            self.assertEqual(snap["data_source"], "SIMULATED")
            self.assertIsNotNone(snap["cpu_pct"])
            self.assertIsNotNone(snap["memory_pct"])

        filtered = self.service.get_microservice_snapshots(
            tenant_filter="BANK_C", service_filter="Transaction Service"
        )
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["service_name"], "Transaction Service")
        self.assertEqual(filtered[0]["tenant_id"], "BANK_C")

    def test_live_mode_microservice_account_service_never_injects_simulated_data(self):
        from dashboard.shared import DashboardTelemetryRepository

        empty_live = BankingDataService(
            DashboardTelemetryRepository(InMemoryBankingStore()),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
            demo_env=None,
        )
        snaps = empty_live.get_microservice_snapshots(
            tenant_filter="BANK_A", service_filter="Account Service"
        )
        self.assertEqual(len(snaps), 1)
        self.assertFalse(snaps[0]["is_simulated"])
        self.assertEqual(snaps[0]["data_source"], "LIVE_AWS")
        self.assertEqual(snaps[0]["health_status"], "NO_DATA")

    def test_analytics_dataset_and_live_mode_never_fabricates_data(self):
        df = self.service.get_analytics_dataset(tenant_filter="All", time_window="All")
        self.assertFalse(df.empty)
        self.assertIn("anomaly_severity", df.columns)
        self.assertTrue((df["data_source"] == "SIMULATED").all())
        fig = multi_series_trend_chart(df, "timestamp", "cpu_usage", "tenant_id", "CPU by Bank")
        self.assertGreater(len(fig.data), 0)
        bar = comparison_bar_chart(
            df.groupby("tenant_id", as_index=False)["cpu_usage"].mean(),
            "tenant_id",
            "cpu_usage",
            title="Mean CPU",
        )
        self.assertGreater(len(bar.data), 0)

        from dashboard.shared import DashboardTelemetryRepository

        empty_live = BankingDataService(
            DashboardTelemetryRepository(InMemoryBankingStore()),
            AlertRepository(table=None),
            InstitutionRepository(table=None, seed_defaults=True),
            mode="LIVE",
            demo_env=None,
        )
        live_df = empty_live.get_analytics_dataset()
        self.assertTrue(live_df.empty)


class Phase2TransactionSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.sim = TransactionSimulator()

    def test_normal_and_abnormal_transaction_generation(self):
        normal = self.sim.simulate_batch(
            tenant_id="BANK_A",
            transaction_type="UPI Transfer",
            amount=250.0,
            count=30,
            scenario="normal",
            seed=7,
        )
        self.assertEqual(normal["summary"]["total_generated"], 30)
        self.assertEqual(
            normal["summary"]["successful"] + normal["summary"]["failed"], 30
        )
        self.assertTrue(all(t["data_source"] == "SIMULATED" for t in normal["transactions"]))

        outage = self.sim.simulate_batch(
            tenant_id="BANK_C",
            transaction_type="Card Payment",
            amount=1000.0,
            count=40,
            scenario="critical_outage",
            seed=7,
        )
        self.assertGreater(outage["summary"]["failure_rate_pct"], 40.0)
        self.assertGreater(outage["summary"]["avg_latency_ms"], 1500.0)

    def test_simulator_bridges_to_real_phase_b_monitoring_pipeline(self):
        store = InMemoryBankingStore()
        alert_repo = AlertRepository(table=None)
        notifier = LocalDemoNotifier(behavior="succeed")

        result = self.sim.simulate_and_monitor(
            tenant_id="BANK_A",
            store=store,
            alert_repository=alert_repo,
            notifier=notifier,
            transaction_type="Wire Transfer",
            amount=5000.0,
            count=25,
            scenario="critical_outage",
            seed=11,
        )
        counts = result["monitoring_counts"]
        self.assertGreaterEqual(counts["saved"], 5)
        self.assertGreaterEqual(counts["incidents_created"], 1)
        self.assertGreaterEqual(counts["notifications_sent"], 1)

        incidents = alert_repo.get_incidents_by_tenant("BANK_A")
        self.assertGreaterEqual(len(incidents), 1)
        self.assertTrue(any(i["severity"] == "CRITICAL" for i in incidents))
        self.assertTrue(any(i.get("notification_status") == "SENT" for i in incidents))

    def test_simulator_payment_service_routing_and_failed_sns_retry_queue(self):
        store = InMemoryBankingStore()
        alert_repo = AlertRepository(table=None)
        notifier = LocalDemoNotifier(behavior="fail")

        result = self.sim.simulate_and_monitor(
            tenant_id="BANK_B",
            store=store,
            alert_repository=alert_repo,
            notifier=notifier,
            transaction_type="Card Payment",
            amount=900.0,
            count=20,
            scenario="elevated_errors",
            seed=13,
        )
        self.assertTrue(all(e["service_name"] == "PAYMENT_GATEWAY" for e in result["telemetry_events"]))
        incidents = alert_repo.get_incidents_by_tenant("BANK_B")
        self.assertGreaterEqual(len(incidents), 1)
        self.assertTrue(any(i.get("notification_status") == "FAILED" for i in incidents))

    def test_simulator_input_validation(self):
        with self.assertRaises(ValueError):
            self.sim.simulate_batch(tenant_id="UNKNOWN", amount=100, count=5)
        with self.assertRaises(ValueError):
            self.sim.simulate_batch(tenant_id="BANK_A", amount=-10, count=5)
        with self.assertRaises(ValueError):
            self.sim.simulate_batch(tenant_id="BANK_A", amount=10, count=0)


class Phase2IncidentAndAlertCenterTests(unittest.TestCase):
    def setUp(self):
        self.fake_st = _build_rich_streamlit_stub()
        self._ctx = _use_streamlit_stub(self.fake_st)
        self._ctx.__enter__()
        sys.modules.pop("dashboard.shared", None)
        self.demo_env = DemoEnvironment(seed=42)
        self.service = BankingDataService(
            self.demo_env.telemetry_repo,
            self.demo_env.alert_repo,
            self.demo_env.institution_repo,
            mode="DEMO",
            demo_env=self.demo_env,
        )

    def tearDown(self):
        sys.modules.pop("dashboard.shared", None)
        self._ctx.__exit__(None, None, None)

    def test_incident_acknowledge_resolve_and_conflict_guard(self):
        open_incs = self.service.get_incidents(status_filter="OPEN")
        self.assertGreaterEqual(len(open_incs), 1)
        target = open_incs[0]

        self.service.update_incident_status(target["tenant_id"], target["incident_id"], "ACKNOWLEDGED")
        refreshed = self.service.get_incidents(search_query=target["incident_id"])
        self.assertEqual(refreshed[0]["status"], "ACKNOWLEDGED")

        self.service.update_incident_status(target["tenant_id"], target["incident_id"], "RESOLVED")
        refreshed2 = self.service.get_incidents(search_query=target["incident_id"])
        self.assertEqual(refreshed2[0]["status"], "RESOLVED")

        with self.assertRaises(IncidentConflict):
            self.service.update_incident_status(target["tenant_id"], target["incident_id"], "ACKNOWLEDGED")

        inc_df = format_incident_dataframe(refreshed2)
        self.assertEqual(len(inc_df), 1)

    def test_alert_center_filters_and_safe_local_retry(self):
        alerts = self.service.get_alerts()
        self.assertGreaterEqual(len(alerts), 1)
        alert_df = format_alert_dataframe(alerts)
        self.assertFalse(alert_df.empty)
        fig = alert_status_chart(alerts)
        self.assertGreater(len(fig.data), 0)

        failed_alerts = self.service.get_alerts(status_filter="FAILED")
        self.assertGreaterEqual(len(failed_alerts), 1)
        target = failed_alerts[0]

        outcome = self.service.simulate_local_retry(
            target["tenant_id"], target["incident_id"], behavior="succeed"
        )
        self.assertTrue(outcome["claimed"])
        self.assertEqual(outcome["updated_incident"]["notification_status"], "SENT")

        live_service = BankingDataService(
            self.demo_env.telemetry_repo,
            self.demo_env.alert_repo,
            self.demo_env.institution_repo,
            mode="LIVE",
            demo_env=None,
        )
        with self.assertRaises(RuntimeError):
            live_service.simulate_local_retry(target["tenant_id"], target["incident_id"])


class Phase2EndToEndPageExecutionTests(unittest.TestCase):
    def test_all_seven_pages_handle_empty_institutions_safely(self):
        class _MinimalSidebar:
            def __init__(self):
                self.warnings = []

            def warning(self, msg):
                self.warnings.append(msg)

            def selectbox(self, *a, **kw):
                raise AssertionError("selectbox must not run for empty institution repo")

        fake_st = types.ModuleType("streamlit")
        fake_st.sidebar = _MinimalSidebar()
        fake_st.cache_resource = lambda fn: fn
        fake_st.stop = lambda: (_ for _ in ()).throw(_StopExec())

        with _use_streamlit_stub(fake_st):
            sys.modules.pop("dashboard.shared", None)
            shared = importlib.import_module("dashboard.shared")
            shared.apply_theme_styles = lambda: None

            class _EmptyInst:
                def get_all_institutions(self):
                    return []

            shared.get_repositories = lambda: (object(), object(), _EmptyInst())

            for page in ALL_SEVEN_PAGES:
                with self.subTest(page=page):
                    fake_st.sidebar.warnings.clear()
                    with self.assertRaises(_StopExec):
                        runpy.run_path(str(ROOT / page), run_name="__main__")
                    self.assertEqual(len(fake_st.sidebar.warnings), 1)
                    self.assertIn("No banking institutions", fake_st.sidebar.warnings[0])
            sys.modules.pop("dashboard.shared", None)

    def test_all_seven_pages_execute_cleanly_in_demo_mode(self):
        fake_st = _build_rich_streamlit_stub()
        with _use_streamlit_stub(fake_st):
            sys.modules.pop("dashboard.shared", None)
            shared = importlib.import_module("dashboard.shared")
            shared.get_repositories = lambda: (_ for _ in ()).throw(RuntimeError("No AWS credentials"))

            app_ns = runpy.run_path(str(ROOT / "dashboard/app.py"), run_name="__main__")
            self.assertEqual(len(app_ns["pages"]), 7)

            for page in ALL_SEVEN_PAGES:
                with self.subTest(page=page):
                    fake_st.recorded["titles"].clear()
                    fake_st.recorded["errors"].clear()
                    runpy.run_path(str(ROOT / page), run_name="__main__")
                    self.assertGreaterEqual(len(fake_st.recorded["titles"]), 1)
                    self.assertEqual(fake_st.recorded["errors"], [])

            fake_st_click = _build_rich_streamlit_stub(click_keys={"sim_run_btn"})
            fake_st_click.session_state["phase2_data_mode"] = "DEMO"
            fake_st_click.session_state["phase2_demo_env"] = DemoEnvironment(seed=42)
            with _use_streamlit_stub(fake_st_click):
                sys.modules.pop("dashboard.shared", None)
                shared2 = importlib.import_module("dashboard.shared")
                shared2.get_repositories = lambda: (_ for _ in ()).throw(RuntimeError("No AWS credentials"))
                runpy.run_path(str(ROOT / "dashboard/pages/2_Transaction_Monitoring.py"), run_name="__main__")
                self.assertIn("sim_last_result", fake_st_click.session_state)
                self.assertGreater(
                    fake_st_click.session_state["sim_last_result"]["summary"]["total_generated"], 0
                )
            sys.modules.pop("dashboard.shared", None)

    def test_live_mode_isolation_and_simulator_never_mutates_live_repos(self):
        fake_st = _build_rich_streamlit_stub(click_keys={"sim_run_btn"})
        with _use_streamlit_stub(fake_st):
            sys.modules.pop("dashboard.shared", None)
            shared = importlib.import_module("dashboard.shared")
            live_store = InMemoryBankingStore()
            live_tel = shared.DashboardTelemetryRepository(live_store)
            live_alerts = AlertRepository(table=None)
            live_inst = InstitutionRepository(table=None, seed_defaults=True)
            shared.get_repositories = lambda: (live_tel, live_alerts, live_inst)
            fake_st.session_state["phase2_data_mode"] = "LIVE"

            for page in ALL_SEVEN_PAGES:
                with self.subTest(live_page=page):
                    fake_st.recorded["errors"].clear()
                    try:
                        runpy.run_path(str(ROOT / page), run_name="__main__")
                    except _StopExec:
                        # Alert Center stops cleanly on empty live alerts after rendering notice
                        pass
                    self.assertEqual(fake_st.recorded["errors"], [])

            # Even though sim_run_btn was clicked on Live mode, live repositories must stay completely clean
            self.assertEqual(live_alerts.get_incidents_by_tenant("BANK_A"), [])
            self.assertEqual(live_tel.get_telemetry_by_tenant("BANK_A"), [])
            sys.modules.pop("dashboard.shared", None)


@unittest.skipUnless(HAS_REAL_STREAMLIT, "Real streamlit package not installed in this environment")
class Phase2RealStreamlitAppTestSuite(unittest.TestCase):
    """Real Streamlit AppTest verification (runs only when streamlit is installed)."""

    def test_all_seven_pages_run_in_real_apptest_demo_mode(self):
        from streamlit.testing.v1 import AppTest
        import dashboard.shared

        with patch.object(
            dashboard.shared,
            "get_repositories",
            side_effect=RuntimeError("Offline AppTest verification"),
        ):
            for page in ALL_SEVEN_PAGES:
                with self.subTest(apptest_page=page):
                    at = AppTest.from_file(str(ROOT / page), default_timeout=30).run()
                    self.assertEqual(len(at.exception), 0, msg=str(at.exception))


if __name__ == "__main__":
    unittest.main()
