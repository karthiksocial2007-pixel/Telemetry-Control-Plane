"""A stale Alert Management tab must warn instead of crashing."""
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import dashboard.shared
from database.alert_repository import AlertRepository

PAGE = Path(__file__).parents[1] / "dashboard/pages/4_Alert_Management.py"


class Institutions:
    def get_all_institutions(self):
        return [{"tenant_id": "BANK_A", "institution_name": "Bank A"}]


class AlertPageTests(unittest.TestCase):
    def test_stale_acknowledge_shows_warning(self):
        repo = AlertRepository()
        repo.save_incident({
            "incident_id": "INC_1", "tenant_id": "BANK_A",
            "service_name": "BANKING_API", "severity": "WARNING",
            "description": "test", "status": "OPEN"})
        with patch.object(dashboard.shared, "get_repositories",
                          return_value=(None, repo, Institutions())):
            page = AppTest.from_file(str(PAGE), default_timeout=30).run()
            # Someone else resolves it while this tab still shows the button.
            repo.update_incident_status("INC_1", "RESOLVED", "BANK_A")
            stale = repo.get_incidents_by_tenant("BANK_A")
            real, calls = repo.get_incidents_by_tenant, []

            def first_read_is_old(tenant):
                calls.append(tenant)
                if len(calls) == 1:
                    return [dict(stale[0], status="OPEN")]
                return real(tenant)

            repo.get_incidents_by_tenant = first_read_is_old
            page.button(key="ack_INC_1").click().run()

        self.assertEqual(len(page.exception), 0)
        self.assertIn("already changed", page.warning[0].value)
        self.assertEqual(real("BANK_A")[0]["status"], "RESOLVED")


if __name__ == "__main__":
    unittest.main()
