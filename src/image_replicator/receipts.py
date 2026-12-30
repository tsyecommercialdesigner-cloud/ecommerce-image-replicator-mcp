"""Local image operation checks shared by preflight and both graphs."""

import os
import re
from pathlib import Path

from .inputs import safe_path
from .provider import SubmissionUnknown
from .storage import Journal, canonical, digest


def same_source(root: Path, first: str, second: str) -> bool:
    a, b = Path(first), Path(second)
    if a.as_posix() == b.as_posix():
        return True
    if a.as_posix().casefold() != b.as_posix().casefold():
        return False
    try:
        return safe_path(root, first).samefile(safe_path(root, second))
    except (ValueError, OSError):
        # Frozen inputs can outlive their source. Don't assume two aliases are distinct.
        return a == b or os.name == "nt"


def valid_retry_history(row: dict) -> bool:
    """Connection failures consume attempts without producing provider IDs."""
    history = row.get("history", [])
    if not isinstance(history, list) or len(history) > row["attempts"]:
        return False
    seen: set[str] = set()
    for entry in history:
        if not isinstance(entry, dict):
            return False
        task = entry.get("task_id")
        result = entry.get("result")
        if (
            not isinstance(task, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task)
            or task in seen
            or not isinstance(result, dict)
            or result.get("status") != "FAILURE"
            or result.get("task_id", task) != task
        ):
            return False
        seen.add(task)
    return True


def valid_receipt(row: dict | None) -> bool:
    if not row or type(row.get("attempts")) is not int or not 0 <= row["attempts"] <= 3:
        return False
    status = row.get("status")
    if status == "new":
        return (
            "task_id" not in row
            and "result" not in row
            and row["attempts"] < 3
            and valid_retry_history(row)
        )
    if not row["attempts"] or status not in (
        "pending",
        "success",
        "downloaded",
        "submitting",
        "unknown",
        "failed",
        "exhausted",
    ):
        return False
    if status in ("pending", "submitting", "unknown") and "result" in row:
        return False
    task = row.get("task_id")
    if status in ("pending", "success", "downloaded") or "task_id" in row:
        if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task):
            return False
    result = row.get("result", {})
    if not isinstance(result, dict) or result.get("task_id", task) != task:
        return False
    if status == "success":
        data = result.get("data")
        items = data.get("data") if isinstance(data, dict) else None
        return isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict)
    return True


def linked_image(journal: Journal, binding: str):
    """A non-null link without a valid receipt means corrupted, never unsubmitted."""
    with journal.connect() as conn:
        link = journal.read_object(conn, "run_job", binding)
        if link is None:
            return None, None
        key = link.get("key")
        if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
            return {}, None
        receipt = journal.read_object(conn, "image", key)
        return link, receipt if valid_receipt(receipt) else None


def check_reconciliation(journal: Journal, operation: str, task_id: str) -> None:
    """Reject known conflicts in this workspace before querying a supplied ID."""
    for key, row in journal.records("image"):
        if key != operation and row.get("task_id") == task_id:
            raise SubmissionUnknown("Task ID belongs to another operation")
        # Even on this operation, an earlier failed attempt is not the missing receipt.
        if any(
            isinstance(item, dict) and item.get("task_id") == task_id
            for item in row.get("history") or []
        ):
            raise SubmissionUnknown("Task ID belongs to an earlier attempt")
    for binding, saved in journal.records("job_result"):
        if saved.get("task_id") != task_id:
            continue
        link = journal.get("run_job", binding) or {}
        if (
            saved.get("operation", link.get("key")) != operation
            or link.get("key", operation) != operation
        ):
            raise SubmissionUnknown("Task ID belongs to a different saved result")


def bind_operation(journal: Journal, binding: str, key: str) -> dict:
    with journal.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = journal.read_object(conn, "run_job", binding)
        row = journal.read_object(conn, "image", key)
        if (prior is not None and (prior.get("key") != key or row is None)) or (
            row is not None and not valid_receipt(row)
        ):
            raise SubmissionUnknown("Missing linked receipt or conflicting operation")
        if row is None:
            row = {"status": "new", "attempts": 0}
            conn.execute("INSERT INTO records VALUES(?,?,?)", ("image", key, canonical(row)))
        if prior is None:
            conn.execute(
                "INSERT INTO records VALUES(?,?,?)", ("run_job", binding, canonical({"key": key}))
            )
        return row


def save_intent(journal: Journal, binding: str, key: str, record: dict, recheck):
    with journal.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        link = journal.read_object(conn, "run_job", binding)
        row = journal.read_object(conn, "image", key)
        if (
            not link
            or link.get("key") != key
            or not row
            or not valid_receipt(row)
            or row["status"] != "new"
            or row["attempts"] != record["attempts"]
            or row.get("history") != record.get("history")
        ):
            raise SubmissionUnknown("Image binding changed before submission")
        recheck()
        record.update(status="submitting", attempts=record["attempts"] + 1)
        conn.execute(
            "UPDATE records SET value=? WHERE kind='image' AND key=?", (canonical(record), key)
        )


def legacy_conflicts(journal, manifest):
    # Inspect all owners before the first query, including downloaded receipts.
    owners: dict[tuple[str, str], set[str]] = {}
    local: dict[int, list[tuple[str, str]]] = {}
    manifests = dict(journal.records("manifest"))
    manifests[manifest["thread_id"]] = manifest
    # Keep historical claims even when the owning manifest or slot is missing.
    history = dict(journal.records("job_result"))
    for tid, other in manifests.items():
        for i, job in enumerate(other["jobs"]):
            link, receipt = linked_image(journal, f"{tid}:{i}")
            saved = history.pop(f"{tid}:{i}", {})
            # Historical claims survive loss of the current binding or image row.
            op = (link or {}).get("key")
            if op is None and not saved.get("operation") and not saved.get("task_id"):
                continue
            task = receipt.get("task_id") if isinstance(receipt, dict) else None
            keys = []
            inconsistent = False
            for label, field, current in (
                ("operation", "operation", op),
                ("task", "task_id", task),
            ):
                prior = saved.get(field)
                if field in saved and prior != current:
                    inconsistent = True
                for value in (current, prior):
                    if isinstance(value, str) and value:
                        keys.append((label, value))
            if inconsistent:
                for identity in keys:
                    owners.setdefault(identity, set()).add("conflicting_history")
            owner = digest(
                [
                    i,
                    job,
                    other.get("products"),
                    other.get("brief"),
                    other.get("options", {}).get("image_model"),
                    op,
                ]
            )
            for identity in keys:
                owners.setdefault(identity, set()).add(owner)
            if tid == manifest["thread_id"]:
                local[i] = keys
    for saved in history.values():
        for label, field in (("operation", "operation"), ("task", "task_id")):
            value = saved.get(field)
            if isinstance(value, str) and value:
                owners.setdefault((label, value), set()).add("orphaned_history")
    return {i for i, keys in local.items() if any(len(owners[k]) > 1 for k in keys)}


def conflict(root, journal, source, thread, operation=None):
    for previous_id, manifest in journal.records("manifest"):
        for index, previous in enumerate(manifest["jobs"]):
            if not same_source(root, source, previous["source"]):
                continue
            link, receipt = linked_image(journal, f"{previous_id}:{index}")
            if link is None:
                continue
            status = receipt.get("status") if receipt else None
            if status in {None, "unknown", "submitting"} or (
                status in {"pending", "success"}
                and previous_id != thread
                and link["key"] != operation
            ):
                return {
                    **({"error_code": "missing_image_receipt"} if not status else {}),
                    "conflict_thread_id": previous_id,
                    "conflict_index": index,
                    "recovery_action": "resume_or_reconcile_original_image_operation",
                }
    return None


def guard_source(root, journal, source, thread, operation=None):
    problem = conflict(root, journal, source, thread, operation)
    if problem:
        error = SubmissionUnknown("Unresolved image receipt; reconcile original task first")
        error.__dict__["diagnostic"] = problem
        raise error
