"""Small stand-in for the BankingIncidents table (tenant_id + incident_id).

Supports only the expressions AlertRepository builds.
"""
import copy
import re
import threading


class ConditionFailed(Exception):
    def __init__(self, item):
        super().__init__("The conditional request failed")
        self.response = {"Error": {"Code": "ConditionalCheckFailedException"}}
        if item is not None:
            self.response["Item"] = item


class FakeIncidentTable:
    def __init__(self, page_size=100):
        self.items = {}
        self.page_size = page_size
        self.query_calls = 0
        # Set to a function to simulate another writer acting just before ours.
        self.before_update = None
        self.last_update_kwargs = None
        self._lock = threading.RLock()

    def put_item(self, Item, ConditionExpression=None):
        key = (Item["tenant_id"], Item["incident_id"])
        with self._lock:
            if ConditionExpression and key in self.items:
                raise ConditionFailed(copy.deepcopy(self.items[key]))
            self.items[key] = copy.deepcopy(Item)

    def query(self, KeyConditionExpression, ExclusiveStartKey=None, **kwargs):
        with self._lock:
            self.query_calls += 1
            tenant = KeyConditionExpression.get_expression()["values"][1]
            keys = sorted(k for k in self.items if k[0] == tenant)
            if ExclusiveStartKey:
                last = (ExclusiveStartKey["tenant_id"],
                        ExclusiveStartKey["incident_id"])
                keys = [k for k in keys if k > last]
            page = keys[:self.page_size]
            response = {"Items": [copy.deepcopy(self.items[k]) for k in page]}
            if len(keys) > len(page):
                response["LastEvaluatedKey"] = dict(
                    zip(("tenant_id", "incident_id"), page[-1]))
            return response

    def update_item(self, Key, UpdateExpression, ConditionExpression,
                    ExpressionAttributeNames=None, ExpressionAttributeValues=None,
                    **kwargs):
        if ExpressionAttributeNames is not None and not ExpressionAttributeNames:
            raise ValueError("ExpressionAttributeNames must not be empty")
        if ExpressionAttributeValues is not None and not ExpressionAttributeValues:
            raise ValueError("ExpressionAttributeValues must not be empty")
        self.last_update_kwargs = {
            "Key": Key,
            "UpdateExpression": UpdateExpression,
            "ConditionExpression": ConditionExpression,
            **({"ExpressionAttributeNames": ExpressionAttributeNames} if ExpressionAttributeNames is not None else {}),
            **({"ExpressionAttributeValues": ExpressionAttributeValues} if ExpressionAttributeValues is not None else {}),
            **kwargs,
        }
        if self.before_update:
            hook, self.before_update = self.before_update, None
            hook()
        with self._lock:
            names = ExpressionAttributeNames or {}
            values = ExpressionAttributeValues or {}
            item = self.items.get((Key["tenant_id"], Key["incident_id"]))
            for condition in ConditionExpression.split(" AND "):
                if item is None:
                    raise ConditionFailed(None)
                if condition.startswith("attribute_not_exists"):
                    name = names[re.search(r"#\w+", condition)[0]]
                    ok = name not in item
                elif condition.startswith("attribute_exists"):
                    ok = True
                else:
                    name = names[condition.split()[0]]
                    allowed = [values[v] for v in re.findall(r":\w+", condition)]
                    ok = item.get(name) in allowed
                if not ok:
                    raise ConditionFailed(copy.deepcopy(item))
            if UpdateExpression.startswith("SET "):
                sets, _, removes = UpdateExpression[4:].partition(" REMOVE ")
            else:
                sets, removes = "", UpdateExpression[7:]
            for part in filter(None, sets.split(", ")):
                name, value = part.split(" = ")
                item[names[name]] = values[value]
            for name in filter(None, removes.split(", ")):
                item.pop(names[name], None)
            return {"Attributes": copy.deepcopy(item)}
