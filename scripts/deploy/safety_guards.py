"""Fail-closed validation for staging resource inventories and queue snapshots."""

from __future__ import annotations

from typing import Any


STAGING_D1_NAME = "autoclip-bridge-staging-db"
INVENTORY_PAGE_SIZE = 100


def select_d1_database_id(
    payload: Any,
    target_name: str = STAGING_D1_NAME,
    page_size: int = INVENTORY_PAGE_SIZE,
) -> str | None:
    """Return the sole matching D1 UUID, or None when safely absent.

    Incomplete inventories, malformed responses, ambiguous names, and invalid
    UUIDs raise ValueError so callers cannot create/select from uncertain data.
    """
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("Cloudflare D1 inventory response was unsuccessful or malformed.")
    results = payload.get("result")
    if not isinstance(results, list):
        raise ValueError("Cloudflare D1 inventory result is not a list.")
    if len(results) >= page_size:
        raise ValueError(f"Cloudflare D1 inventory reached the {page_size}-item page cap.")
    if any(not isinstance(item, dict) or not isinstance(item.get("name"), str) for item in results):
        raise ValueError("Cloudflare D1 inventory contains malformed database entries.")

    matches = [item for item in results if item.get("name") == target_name]
    if len(matches) > 1:
        raise ValueError(f"Multiple D1 databases named {target_name!r} were returned.")
    if not matches:
        return None

    database_id = matches[0].get("uuid")
    if not isinstance(database_id, str) or not database_id.strip() or database_id.strip().lower() == "null":
        raise ValueError("The matching staging D1 database has no valid UUID.")
    return database_id.strip()


def validate_task_snapshot(payload: Any, page_size: int = INVENTORY_PAGE_SIZE) -> list[dict[str, Any]]:
    """Return a verified task list, rejecting incomplete or active snapshots."""
    if not isinstance(payload, dict):
        raise ValueError("Staging task snapshot is malformed.")
    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("Staging task snapshot has no valid task list.")
    if len(tasks) >= page_size:
        raise ValueError(f"Staging task list reached its {page_size}-item visibility cap.")
    if any(not isinstance(task, dict) for task in tasks):
        raise ValueError("Staging task snapshot contains malformed entries.")
    allowed_statuses = {"queued", "running", "succeeded", "failed"}
    if any(not isinstance(task.get("status"), str) or task["status"] not in allowed_statuses for task in tasks):
        raise ValueError("Staging task snapshot contains a missing or unknown status.")
    if any(task["status"] in ("queued", "running") for task in tasks):
        raise ValueError("Staging has queued/running work; refusing to interfere.")
    return tasks
