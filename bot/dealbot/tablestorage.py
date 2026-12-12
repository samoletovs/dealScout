"""Azure Table Storage backend — the same contract as SQLite, durable in the cloud.

Serverless Functions plans persist no local disk, so a SQLite file on the instance would forget
every profile on the next recycle while looking perfectly healthy. Table Storage costs pennies
and lives in the storage account the Function App needs anyway.

The app authenticates with its **managed identity** (``DEALBOT_TABLE_URL``, role *Storage Table
Data Contributor* granted in Bicep), so no storage key appears in configuration. A connection
string (``DEALBOT_TABLE_CONNECTION``) is accepted for the Azurite emulator and local debugging.

Queries use the SDK's ``parameters`` substitution rather than string-built OData filters.
"""

from __future__ import annotations

from typing import Any

from .storage import Row, check_key, check_table, decode, encode, iso, utc_now


class TableBackend:
    def __init__(
        self,
        *,
        account_url: str = "",
        connection_string: str = "",
        prefix: str = "",
        service: Any = None,
    ) -> None:
        if service is None:
            from azure.data.tables import TableServiceClient

            if account_url:
                from azure.identity import DefaultAzureCredential

                service = TableServiceClient(endpoint=account_url, credential=DefaultAzureCredential())
            elif connection_string:
                service = TableServiceClient.from_connection_string(connection_string)
            else:
                raise ValueError("TableBackend needs DEALBOT_TABLE_URL or DEALBOT_TABLE_CONNECTION")
        self._service = service
        self.prefix = prefix
        self._clients: dict[str, Any] = {}

    def _table(self, table: str) -> Any:
        name = check_table(f"{self.prefix}{check_table(table)}")
        client = self._clients.get(name)
        if client is None:
            self._service.create_table_if_not_exists(name)
            client = self._service.get_table_client(name)
            self._clients[name] = client
        return client

    def table_names(self) -> list[str]:
        """Physical names of the tables this process has touched (tests clean up with it)."""
        return list(self._clients)

    @staticmethod
    def _entity(pk: str, rk: str, data: dict[str, Any], ts: str | None) -> dict[str, Any]:
        return {
            "PartitionKey": check_key(pk),
            "RowKey": check_key(rk),
            "ts": ts or iso(utc_now()),
            "data": encode(data),
        }

    @staticmethod
    def _row(entity: Any) -> Row:
        return Row(
            str(entity["PartitionKey"]), str(entity["RowKey"]), str(entity.get("ts") or ""),
            decode(entity.get("data")),
        )

    def _read(self, table: str, pk: str, rk: str) -> Any:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self._table(table).get_entity(check_key(pk), check_key(rk))
        except ResourceNotFoundError:
            return None

    def get(self, table: str, pk: str, rk: str) -> dict[str, Any] | None:
        entity = self._read(table, pk, rk)
        return decode(entity.get("data")) if entity is not None else None

    def put(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> None:
        from azure.data.tables import UpdateMode

        self._table(table).upsert_entity(self._entity(pk, rk, data, ts), mode=UpdateMode.REPLACE)

    def insert(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> bool:
        from azure.core.exceptions import ResourceExistsError

        try:
            self._table(table).create_entity(self._entity(pk, rk, data, ts))
        except ResourceExistsError:
            return False
        return True

    def take(self, table: str, pk: str, rk: str) -> dict[str, Any] | None:
        """Consume a row so that exactly one caller wins.

        The delete is ETag-conditional and sent as a one-operation transaction. A plain
        ``delete_entity`` will not do: the SDK reports success when the row is already gone
        (HTTP 404), so two callers racing for one invite code would both "consume" it. In a
        transaction both 404 and 412 raise ``TableTransactionError``, which means "lost".
        """
        from azure.core import MatchConditions
        from azure.data.tables import TableTransactionError

        entity = self._read(table, pk, rk)
        if entity is None:
            return None
        condition = {"etag": entity.metadata["etag"], "match_condition": MatchConditions.IfNotModified}
        try:
            self._table(table).submit_transaction([("delete", entity, condition)])
        except TableTransactionError:
            return None
        return decode(entity.get("data"))

    def delete(self, table: str, pk: str, rk: str) -> bool:
        existed = self._read(table, pk, rk) is not None
        if existed:
            self._table(table).delete_entity(check_key(pk), check_key(rk))
        return existed

    def partition(self, table: str, pk: str) -> list[Row]:
        entities = self._table(table).query_entities(
            "PartitionKey eq @pk", parameters={"pk": check_key(pk)}
        )
        return sorted((self._row(e) for e in entities), key=lambda r: r.rk)

    def scan(self, table: str, since: str | None = None) -> list[Row]:
        client = self._table(table)
        if since:
            entities = client.query_entities("ts ge @since", parameters={"since": str(since)})
        else:
            entities = client.list_entities()
        return sorted((self._row(e) for e in entities), key=lambda r: (r.pk, r.rk))

    def drop_partition(self, table: str, pk: str) -> int:
        client = self._table(table)
        keys = [
            (e["PartitionKey"], e["RowKey"])
            for e in client.query_entities(
                "PartitionKey eq @pk", parameters={"pk": check_key(pk)},
                select=["PartitionKey", "RowKey"],
            )
        ]
        for partition_key, row_key in keys:
            client.delete_entity(partition_key, row_key)
        return len(keys)
