"""A LangGraph checkpointer on DynamoDB, for paused threads on Lambda.

On Lambda each instance has its own memory, so a delete paused on one instance has to be
confirmable on another. This saver keeps checkpoints and pending writes in one table:

========== ====================================================== ==========================
``pk``     ``sk``                                                 other attributes
========== ====================================================== ==========================
thread id  ``c#<checkpoint_ns>#<checkpoint_id>``                  ``parent_id``, ``type``,
                                                                  ``checkpoint`` (B),
                                                                  ``metadata`` (B)
thread id  ``w#<checkpoint_ns>#<checkpoint_id>#<task_id>#<idx>``  ``task_id``, ``task_path``,
                                                                  ``idx``, ``channel``,
                                                                  ``type``, ``value`` (B)
========== ====================================================== ==========================

Every item carries ``expires_at`` (epoch seconds), the table's TTL attribute. DynamoDB deletes
expired items up to a few days late, so reads skip them too. Checkpoint ids are time-ordered
(uuid6), so the newest checkpoint is the last ``c#`` key of the thread.

Only the sync methods are implemented; the agent runs the graph synchronously. One checkpoint
has to fit in a 400 KB item, which a paused chat turn does by a wide margin.
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator, Sequence
from typing import Any, Callable

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)

DEFAULT_TTL = 15 * 60


def _binary(value: Any) -> bytes:
    """boto3 returns Binary attributes as ``Binary``; serde wants bytes."""
    return bytes(value.value) if hasattr(value, "value") else bytes(value)


class DynamoDBSaver(BaseCheckpointSaver[str]):
    """Checkpoints in a DynamoDB table with ``pk``/``sk`` string keys and ``expires_at`` TTL."""

    expires_items = True  # the agent does not need to sweep this saver

    def __init__(
        self,
        table: Any,
        *,
        ttl_seconds: int = DEFAULT_TTL,
        clock: Callable[[], float] = time.time,
        serde: Any = None,
    ) -> None:
        super().__init__(serde=serde)
        self.table = table
        self.ttl_seconds = ttl_seconds
        self.clock = clock

    @classmethod
    def from_table_name(cls, name: str, **kwargs: Any) -> "DynamoDBSaver":
        import boto3

        return cls(boto3.resource("dynamodb").Table(name), **kwargs)

    # ------------------------------------------------------------------ helpers
    def _expires_at(self) -> int:
        return int(self.clock()) + self.ttl_seconds

    def _live(self, item: dict[str, Any]) -> bool:
        return int(item.get("expires_at", 0)) > self.clock()

    def _query(self, thread_id: str, prefix: str | None, **kwargs: Any) -> Iterator[dict[str, Any]]:
        condition = Key("pk").eq(thread_id)
        if prefix:
            condition = condition & Key("sk").begins_with(prefix)
        args = {"KeyConditionExpression": condition, **kwargs}
        while True:
            page = self.table.query(**args)
            yield from page.get("Items", [])
            if "LastEvaluatedKey" not in page or "Limit" in kwargs:
                return
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _writes(self, thread_id: str, ns: str, checkpoint_id: str) -> list[tuple[str, str, Any]]:
        items = [i for i in self._query(thread_id, f"w#{ns}#{checkpoint_id}#") if self._live(i)]
        items.sort(key=lambda i: (i.get("task_path", ""), i["task_id"], int(i["idx"])))
        return [
            (i["task_id"], i["channel"], self.serde.loads_typed((i["type"], _binary(i["value"]))))
            for i in items
        ]

    def _tuple(self, item: dict[str, Any]) -> CheckpointTuple:
        thread_id = item["pk"]
        _, ns, checkpoint_id = item["sk"].split("#", 2)
        parent_id = item.get("parent_id")
        return CheckpointTuple(
            config={"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": checkpoint_id}},
            checkpoint=self.serde.loads_typed((item["type"], _binary(item["checkpoint"]))),
            metadata=self.serde.loads_typed((item["metadata_type"], _binary(item["metadata"]))),
            parent_config=(
                {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": parent_id}}
                if parent_id
                else None
            ),
            pending_writes=self._writes(thread_id, ns, checkpoint_id),
        )

    # ------------------------------------------------------------------ BaseCheckpointSaver
    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id = str(config["configurable"]["thread_id"])
        ns = config["configurable"].get("checkpoint_ns", "")
        if checkpoint_id := get_checkpoint_id(config):
            item = self.table.get_item(Key={"pk": thread_id, "sk": f"c#{ns}#{checkpoint_id}"}).get("Item")
        else:
            # The newest checkpoint expires last, so if it has expired the whole thread has.
            item = next(self._query(thread_id, f"c#{ns}#", ScanIndexForward=False, Limit=1), None)
        if item is None or not self._live(item):
            return None
        return self._tuple(item)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        """Newest first. Without a config this scans the table, which is for tests and tools only."""
        if config is None:
            items = self._scan_checkpoints()
        else:
            configurable = config["configurable"]
            prefix = f"c#{configurable['checkpoint_ns']}#" if "checkpoint_ns" in configurable else "c#"
            items = list(self._query(str(configurable["thread_id"]), prefix))
            if checkpoint_id := get_checkpoint_id(config):
                items = [i for i in items if i["sk"].endswith(f"#{checkpoint_id}")]
        before_id = get_checkpoint_id(before) if before else None
        items = [i for i in items if self._live(i) and (before_id is None or i["sk"].rsplit("#", 1)[1] < before_id)]
        items.sort(key=lambda i: i["sk"].rsplit("#", 1)[1], reverse=True)
        count = 0
        for item in items:
            found = self._tuple(item)
            if filter and any(found.metadata.get(k) != v for k, v in filter.items()):
                continue
            yield found
            count += 1
            if limit is not None and count >= limit:
                return

    def _scan_checkpoints(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        args: dict[str, Any] = {}
        while True:
            page = self.table.scan(**args)
            items += [i for i in page.get("Items", []) if i["sk"].startswith("c#")]
            if "LastEvaluatedKey" not in page:
                return items
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id = str(config["configurable"]["thread_id"])
        ns = config["configurable"].get("checkpoint_ns", "")
        type_, blob = self.serde.dumps_typed(checkpoint)
        meta_type, meta_blob = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))
        item: dict[str, Any] = {
            "pk": thread_id,
            "sk": f"c#{ns}#{checkpoint['id']}",
            "type": type_,
            "checkpoint": blob,
            "metadata_type": meta_type,
            "metadata": meta_blob,
            "expires_at": self._expires_at(),
        }
        if parent_id := config["configurable"].get("checkpoint_id"):
            item["parent_id"] = parent_id
        self.table.put_item(Item=item)
        return {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns, "checkpoint_id": checkpoint["id"]}}

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Special channels (errors, interrupts, resumes) replace; other writes are kept if present."""
        thread_id = str(config["configurable"]["thread_id"])
        ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]
        replace = all(channel in WRITES_IDX_MAP for channel, _ in writes)
        for idx, (channel, value) in enumerate(writes):
            idx = WRITES_IDX_MAP.get(channel, idx)
            type_, blob = self.serde.dumps_typed(value)
            item = {
                "pk": thread_id,
                "sk": f"w#{ns}#{checkpoint_id}#{task_id}#{idx}",
                "task_id": task_id,
                "task_path": task_path,
                "idx": idx,
                "channel": channel,
                "type": type_,
                "value": blob,
                "expires_at": self._expires_at(),
            }
            if replace:
                self.table.put_item(Item=item)
                continue
            try:
                self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(sk)")
            except ClientError as exc:
                if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise

    def delete_thread(self, thread_id: str) -> None:
        keys = [{"pk": i["pk"], "sk": i["sk"]} for i in self._query(str(thread_id), None, ProjectionExpression="pk, sk")]
        with self.table.batch_writer() as batch:
            for key in keys:
                batch.delete_item(Key=key)

    def get_next_version(self, current: str | None, channel: None = None) -> str:
        """Same scheme as the in-memory and SQLite savers: a zero-padded counter plus a random tail."""
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(current.split(".")[0])
        return f"{current_v + 1:032}.{random.random():016}"
