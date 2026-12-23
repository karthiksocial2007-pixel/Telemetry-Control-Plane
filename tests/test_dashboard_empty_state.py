"""Exercise all six Streamlit entry points against an empty institutions table.

A tiny Streamlit test double is used because this test needs only warning/stop;
it does not require a browser or a running Streamlit server. Pre-existing
sys.modules entries (including real Streamlit and dashboard.shared) are always
saved and restored so other dashboard or AppTest modules are unaffected.
"""
import importlib
import runpy
import sys
import types
import unittest
from pathlib import Path

_MISSING = object()


class DashboardStop(Exception):
    pass


class Sidebar:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)

    def selectbox(self, *args, **kwargs):
        raise AssertionError("selectbox must not run for an empty institution table")


class EmptyDashboardTests(unittest.TestCase):
    def setUp(self):
        self._saved_modules = {
            name: sys.modules.get(name, _MISSING)
            for name in ("streamlit", "dashboard.shared")
        }
        package = sys.modules.get("dashboard")
        self._saved_shared_attr = getattr(package, "shared", _MISSING)
        fake = types.ModuleType("streamlit")
        fake.sidebar = Sidebar()
        fake.cache_resource = lambda function: function
        fake.stop = lambda: (_ for _ in ()).throw(DashboardStop())
        sys.modules["streamlit"] = fake
        sys.modules.pop("dashboard.shared", None)
        self.shared = importlib.import_module("dashboard.shared")
        self.shared.apply_theme_styles = lambda: None

        class EmptyInstitutions:
            def get_all_institutions(self):
                return []

        self.repos = (object(), object(), EmptyInstitutions())
        self.shared.get_repositories = lambda: self.repos
        self.fake = fake

    def tearDown(self):
        for name, original in self._saved_modules.items():
            if original is _MISSING:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
        # Importing a submodule also sets an attribute on its package.
        package = sys.modules.get("dashboard")
        if package is not None:
            if self._saved_shared_attr is not _MISSING:
                package.shared = self._saved_shared_attr
            elif hasattr(package, "shared"):
                del package.shared

    def test_all_six_entry_points_warn_and_stop(self):
        root = Path(__file__).resolve().parents[1]
        pages = [
            "dashboard/overview.py",
            "dashboard/pages/1_Institution_Monitoring.py",
            "dashboard/pages/2_Transaction_Monitoring.py",
            "dashboard/pages/3_Infrastructure_Monitoring.py",
            "dashboard/pages/4_Alert_Management.py",
            "dashboard/pages/5_Historical_Reports.py",
        ]
        for page in pages:
            with self.subTest(page=page):
                self.fake.sidebar.warnings.clear()
                with self.assertRaises(DashboardStop):
                    runpy.run_path(str(root / page), run_name="__main__")
                self.assertEqual(len(self.fake.sidebar.warnings), 1)
                self.assertIn("No banking institutions", self.fake.sidebar.warnings[0])


class EmptyDashboardIsolationTests(unittest.TestCase):
    def test_teardown_restores_preexisting_streamlit_module(self):
        sentinel_st = types.ModuleType("streamlit")
        sentinel_shared = types.ModuleType("dashboard.shared")
        prev_st = sys.modules.get("streamlit", _MISSING)
        prev_shared = sys.modules.get("dashboard.shared", _MISSING)
        try:
            sys.modules["streamlit"] = sentinel_st
            sys.modules["dashboard.shared"] = sentinel_shared
            case = EmptyDashboardTests("test_all_six_entry_points_warn_and_stop")
            case.setUp()
            try:
                self.assertIsNot(sys.modules["streamlit"], sentinel_st)
            finally:
                case.tearDown()
            self.assertIs(sys.modules.get("streamlit"), sentinel_st)
            self.assertIs(sys.modules.get("dashboard.shared"), sentinel_shared)
        finally:
            if prev_st is _MISSING:
                sys.modules.pop("streamlit", None)
            else:
                sys.modules["streamlit"] = prev_st
            if prev_shared is _MISSING:
                sys.modules.pop("dashboard.shared", None)
            else:
                sys.modules["dashboard.shared"] = prev_shared


if __name__ == "__main__":
    unittest.main()
