"""repository.py の DynamoDB 実装。

テーブルは2つ。どちらも利用者ごとのパーティションに項目を置く。

| テーブル | 項目     | pk         | sk           | 主な属性                         |
|----------|----------|------------|--------------|----------------------------------|
| receipts | レシート | USER#<sub> | RECEIPT#<id> | by_date_sk（LSI）、レシートの内容 |
| receipts | 件数     | USER#<sub> | META         | receipt_count                    |
| usage    | 利用回数 | USER#<sub> | <YYYY-MM>    | calls                            |

件数はレシートと同じトランザクションで書き換えるので、receipts テーブルに置く。
購入日での検索は LSI `by_date`（sk = "<YYYY-MM-DD>#<id>"）を使う。
LSI の sk はレシートだけが持つので、件数の項目はインデックスに入らない。
"""

import base64
import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from botocore.exceptions import ClientError

from receipt_kakeibo.errors import InvalidInput
from receipt_kakeibo.models import LineItem, Receipt
from receipt_kakeibo.repository import ReceiptPage, ReceiptQuery

PK = "pk"
SK = "sk"
BY_DATE_INDEX = "by_date"
BY_DATE_SK = "by_date_sk"
META_SK = "META"

# フィルタで読み飛ばす項目があるため、1回のクエリでは要求件数より多めに読む
_QUERY_BATCH = 50


def usage_table_definition(table_name: str) -> dict[str, Any]:
    """Definition of the usage table, for creating it in tests. Keep in sync with CDK."""
    return {
        "TableName": table_name,
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": PK, "AttributeType": "S"},
            {"AttributeName": SK, "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": PK, "KeyType": "HASH"},
            {"AttributeName": SK, "KeyType": "RANGE"},
        ],
    }


def receipts_table_definition(table_name: str) -> dict[str, Any]:
    """Definition of the receipts table, for creating it in tests. Keep in sync with CDK."""
    return {
        "TableName": table_name,
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": PK, "AttributeType": "S"},
            {"AttributeName": SK, "AttributeType": "S"},
            {"AttributeName": BY_DATE_SK, "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": PK, "KeyType": "HASH"},
            {"AttributeName": SK, "KeyType": "RANGE"},
        ],
        "LocalSecondaryIndexes": [
            {
                "IndexName": BY_DATE_INDEX,
                "KeySchema": [
                    {"AttributeName": PK, "KeyType": "HASH"},
                    {"AttributeName": BY_DATE_SK, "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    }


def _user_pk(user_id: str) -> str:
    return f"USER#{user_id}"


def _receipt_sk(receipt_id: str) -> str:
    return f"RECEIPT#{receipt_id}"


def _is_condition_failure(error: ClientError) -> bool:
    code = error.response["Error"]["Code"]
    if code == "ConditionalCheckFailedException":
        return True
    if code == "TransactionCanceledException":
        reasons = error.response.get("CancellationReasons", [])
        return any(r.get("Code") == "ConditionalCheckFailed" for r in reasons)
    return False


class DynamoDBReceiptRepository:
    def __init__(self, table: Any) -> None:
        """table は boto3.resource("dynamodb").Table(...)。"""
        self._table = table
        # resource の client は Python の値をそのまま受け付ける（トランザクションに使う）
        self._client = table.meta.client

    def add(self, receipt: Receipt, *, max_count: int | None) -> bool:
        pk = _user_pk(receipt.user_id)
        count_update: dict[str, Any] = {
            "TableName": self._table.name,
            "Key": {PK: pk, SK: META_SK},
            "UpdateExpression": "SET receipt_count = if_not_exists(receipt_count, :zero) + :one",
            "ExpressionAttributeValues": {":zero": 0, ":one": 1},
        }
        if max_count is not None:
            count_update["ConditionExpression"] = (
                "attribute_not_exists(receipt_count) OR receipt_count < :max"
            )
            count_update["ExpressionAttributeValues"][":max"] = max_count
        try:
            self._client.transact_write_items(
                TransactItems=[
                    {"Update": count_update},
                    {
                        "Put": {
                            "TableName": self._table.name,
                            "Item": _to_item(receipt),
                            "ConditionExpression": "attribute_not_exists(pk)",
                        }
                    },
                ]
            )
        except ClientError as e:
            if _is_condition_failure(e):
                return False
            raise
        return True

    def get(self, user_id: str, receipt_id: str) -> Receipt | None:
        res = self._table.get_item(
            Key={PK: _user_pk(user_id), SK: _receipt_sk(receipt_id)}, ConsistentRead=True
        )
        item = res.get("Item")
        return _from_item(item) if item else None

    def replace(self, old: Receipt, new: Receipt) -> None:
        if (old.user_id, old.receipt_id) != (new.user_id, new.receipt_id):
            raise ValueError("user_id and receipt_id cannot be changed")
        # LSI の sk も一緒に書き換わるので、購入日が変わっても新しい日付で検索できる
        self._table.put_item(Item=_to_item(new), ConditionExpression="attribute_exists(pk)")

    def delete(self, user_id: str, receipt_id: str) -> bool:
        pk = _user_pk(user_id)
        try:
            self._client.transact_write_items(
                TransactItems=[
                    {
                        "Delete": {
                            "TableName": self._table.name,
                            "Key": {PK: pk, SK: _receipt_sk(receipt_id)},
                            "ConditionExpression": "attribute_exists(pk)",
                        }
                    },
                    {
                        "Update": {
                            "TableName": self._table.name,
                            "Key": {PK: pk, SK: META_SK},
                            "UpdateExpression": "SET receipt_count = receipt_count - :one",
                            "ConditionExpression": "receipt_count > :zero",
                            "ExpressionAttributeValues": {":one": 1, ":zero": 0},
                        }
                    },
                ]
            )
        except ClientError as e:
            if _is_condition_failure(e):
                return False
            raise
        return True

    def query(self, user_id: str, query: ReceiptQuery) -> ReceiptPage:
        pk = _user_pk(user_id)
        low = query.date_from.isoformat() if query.date_from else "0000-00-00"
        # "#" の後ろにレシートIDが続くので、終了日の全件を含めるために大きな文字を付ける
        high = (query.date_to.isoformat() if query.date_to else "9999-99-99") + "#￿"

        params: dict[str, Any] = {
            "IndexName": BY_DATE_INDEX,
            "KeyConditionExpression": "#pk = :pk AND #d BETWEEN :low AND :high",
            "ExpressionAttributeNames": {"#pk": PK, "#d": BY_DATE_SK},
            "ExpressionAttributeValues": {":pk": pk, ":low": low, ":high": high},
            "ScanIndexForward": False,
        }
        if query.store_contains:
            # store は予約語なので、属性名はプレースホルダで指定する
            params["FilterExpression"] = "contains(#store, :store)"
            params["ExpressionAttributeNames"]["#store"] = "store"
            params["ExpressionAttributeValues"][":store"] = query.store_contains

        start_key = _decode_cursor(query.cursor, pk) if query.cursor else None
        found: list[dict[str, Any]] = []
        # 次のページがあるかを知るため、要求件数より1件多く集める
        while len(found) <= query.limit:
            if start_key:
                params["ExclusiveStartKey"] = start_key
            res = self._table.query(Limit=_QUERY_BATCH, **params)
            found.extend(res.get("Items", []))
            start_key = res.get("LastEvaluatedKey")
            if not start_key:
                break

        page_items = found[: query.limit]
        has_more = len(found) > query.limit
        next_cursor = _encode_cursor(page_items[-1]) if has_more else None
        return ReceiptPage(tuple(_from_item(i) for i in page_items), next_cursor)

    def count(self, user_id: str) -> int:
        res = self._table.get_item(Key={PK: _user_pk(user_id), SK: META_SK}, ConsistentRead=True)
        return int(res.get("Item", {}).get("receipt_count", 0))


class DynamoDBUsageRepository:
    def __init__(self, table: Any) -> None:
        self._table = table

    def try_increment(self, user_id: str, month: str, *, limit: int | None) -> int | None:
        params: dict[str, Any] = {
            "Key": {PK: _user_pk(user_id), SK: month},
            "UpdateExpression": "ADD calls :one",
            "ExpressionAttributeValues": {":one": 1},
            "ReturnValues": "UPDATED_NEW",
        }
        if limit is not None:
            params["ConditionExpression"] = "attribute_not_exists(calls) OR calls < :limit"
            params["ExpressionAttributeValues"][":limit"] = limit
        try:
            res = self._table.update_item(**params)
        except ClientError as e:
            if _is_condition_failure(e):
                return None
            raise
        return int(res["Attributes"]["calls"])

    def get(self, user_id: str, month: str) -> int:
        res = self._table.get_item(Key={PK: _user_pk(user_id), SK: month}, ConsistentRead=True)
        return int(res.get("Item", {}).get("calls", 0))


def _to_item(r: Receipt) -> dict[str, Any]:
    item: dict[str, Any] = {
        PK: _user_pk(r.user_id),
        SK: _receipt_sk(r.receipt_id),
        BY_DATE_SK: f"{r.purchased_on.isoformat()}#{r.receipt_id}",
        "receipt_id": r.receipt_id,
        "user_id": r.user_id,
        "store": r.store,
        "purchased_on": r.purchased_on.isoformat(),
        "total": r.total,
        "items": [{"name": i.name, "amount": i.amount, "quantity": i.quantity} for i in r.items],
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }
    if r.tax is not None:
        item["tax"] = r.tax
    if r.purchased_at_time is not None:
        item["purchased_at_time"] = r.purchased_at_time.isoformat(timespec="minutes")
    return item


def _from_item(item: dict[str, Any]) -> Receipt:
    tax = item.get("tax")
    purchased_at_time = item.get("purchased_at_time")
    return Receipt(
        receipt_id=item["receipt_id"],
        user_id=item["user_id"],
        store=item["store"],
        purchased_on=date.fromisoformat(item["purchased_on"]),
        total=_int(item["total"]),
        tax=None if tax is None else _int(tax),
        items=tuple(
            LineItem(name=i["name"], amount=_int(i["amount"]), quantity=_int(i["quantity"]))
            for i in item.get("items", [])
        ),
        purchased_at_time=None
        if purchased_at_time is None
        else time.fromisoformat(purchased_at_time),
        created_at=datetime.fromisoformat(item["created_at"]),
        updated_at=datetime.fromisoformat(item["updated_at"]),
    )


def _int(value: Decimal | int) -> int:
    return int(value)


def _encode_cursor(item: dict[str, Any]) -> str:
    key = {PK: item[PK], SK: item[SK], BY_DATE_SK: item[BY_DATE_SK]}
    return base64.urlsafe_b64encode(json.dumps(key).encode()).decode()


def _decode_cursor(cursor: str, expected_pk: str) -> dict[str, str]:
    invalid = InvalidInput("cursor is invalid")
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, UnicodeDecodeError):
        raise invalid from None
    if not isinstance(decoded, dict) or set(decoded) != {PK, SK, BY_DATE_SK}:
        raise invalid
    key = {k: v for k, v in decoded.items() if isinstance(v, str)}
    # 値がすべて文字列で、自分のパーティションを指すカーソルだけを受け付ける
    if len(key) != len(decoded) or key[PK] != expected_pk:
        raise invalid
    return key
