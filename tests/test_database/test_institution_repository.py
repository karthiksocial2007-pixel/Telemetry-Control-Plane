import unittest

from database.institution_repository import InstitutionRepository


class TestInstitutionRepository(unittest.TestCase):
    def setUp(self):
        self.repo = InstitutionRepository()

    def test_default_institutions_and_services(self):
        all_inst = self.repo.get_all_institutions()
        self.assertEqual(len(all_inst), 3)

        bank_a = self.repo.get_institution("BANK_A")
        self.assertEqual(bank_a["institution_name"], "ABC Bank")

        services = self.repo.get_services("BANK_A")
        self.assertEqual(len(services), 5)
        self.assertIn("Payment Gateway", services)
        self.assertIn("Database Service", services)

    def test_missing_institution_returns_none_and_empty_services(self):
        self.assertIsNone(self.repo.get_institution("UNKNOWN"))
        self.assertEqual(self.repo.get_services("UNKNOWN"), [])


if __name__ == "__main__":
    unittest.main()
