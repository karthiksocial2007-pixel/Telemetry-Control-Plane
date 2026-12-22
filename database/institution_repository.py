DEFAULT_INSTITUTIONS = {
    "BANK_A": {
        "tenant_id": "BANK_A",
        "institution_name": "ABC Bank",
        "institution_status": "ACTIVE",
        "registered_services": [
            "Payment Gateway",
            "Transaction Processor",
            "Banking API",
            "Authentication Service",
            "Database Service",
        ],
    },
    "BANK_B": {
        "tenant_id": "BANK_B",
        "institution_name": "XYZ Bank",
        "institution_status": "ACTIVE",
        "registered_services": [
            "Payment Gateway",
            "Transaction Processor",
            "Banking API",
            "Authentication Service",
            "Database Service",
        ],
    },
    "BANK_C": {
        "tenant_id": "BANK_C",
        "institution_name": "PQR Finance",
        "institution_status": "ACTIVE",
        "registered_services": [
            "Payment Gateway",
            "Transaction Processor",
            "Banking API",
            "Authentication Service",
            "Database Service",
        ],
    },
}


class InstitutionRepository:
    """Manages registered banking institutions and their monitored services."""

    def __init__(self, table=None, seed_defaults=True):
        self.table = table
        self._store = {}
        if seed_defaults and table is None:
            for tenant_id, data in DEFAULT_INSTITUTIONS.items():
                self._store[tenant_id] = dict(data)

    def save_institution(self, institution):
        if not isinstance(institution, dict) or not institution.get("tenant_id"):
            raise ValueError("Institution must be a dict with tenant_id")

        record = dict(institution)
        if self.table is not None:
            self.table.put_item(Item=record)
        else:
            self._store[record["tenant_id"]] = record
        return dict(record)

    def get_all_institutions(self):
        if self.table is not None:
            response = self.table.scan()
            return response.get("Items", [])
        return [dict(v) for v in self._store.values()]

    def get_institution(self, tenant_id):
        if self.table is not None:
            response = self.table.get_item(Key={"tenant_id": tenant_id})
            return response.get("Item")
        item = self._store.get(tenant_id)
        return dict(item) if item else None

    def get_services(self, tenant_id):
        institution = self.get_institution(tenant_id)
        if not institution:
            return []
        return list(institution.get("registered_services", []))
