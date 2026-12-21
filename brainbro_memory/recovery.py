"""Offline administrator utility; no agent-facing recovery override."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from .client import BrainBroError
from .outbox import Outbox, fingerprint


def recover(
    home, endpoint, collection, *, confirm_reconciled=False, acknowledge=None, item_id=None
):
    # Do not create state when an administrator mistypes the profile or scope.
    home = Path(home).resolve(strict=True)
    collection = str(UUID(collection))
    scope = fingerprint(endpoint + "\n" + collection)
    directory = home / "brainbro-memory"
    for suffix in (".sqlite3", ".guard"):
        path = directory / (scope + suffix)
        if not path.is_file() or path.is_symlink():
            raise BrainBroError("No existing local state for the supplied profile and scope.")
    outbox = Outbox(home, SimpleNamespace(url=endpoint, collection_id=collection))
    if acknowledge or item_id:
        if not confirm_reconciled or not acknowledge:
            raise BrainBroError("Explicit confirmation and a queue operation ID are required.")
        operation = str(UUID(acknowledge))
        outbox.reconcile_head(operation, str(UUID(item_id)) if item_id else None)
    elif confirm_reconciled:
        outbox.clear_recall_after_reconciliation()
    # A malformed next entry must not make a committed acknowledgement look refused.
    if confirm_reconciled:
        return {"recall_blocked": outbox.recall_blocked(), "pending": outbox.pending()}
    pending, head = outbox.sync_status()
    result = {"recall_blocked": outbox.recall_blocked(), "pending": pending}
    if head:
        result["pending_head"] = head
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--collection", required=True)
    parser.add_argument(
        "--confirm-reconciled",
        action="store_true",
        help="After stopping Hermes and manually reconciling native and remote memory, clear recall.",
    )
    parser.add_argument("--acknowledge-operation", help="Manually verified FIFO head UUID.")
    parser.add_argument("--item-id", help="Verified remote UUID for an acknowledged add/replace.")
    args = parser.parse_args()
    try:
        result = recover(
            args.home,
            args.endpoint,
            args.collection,
            confirm_reconciled=args.confirm_reconciled,
            acknowledge=args.acknowledge_operation,
            item_id=args.item_id,
        )
    except (ValueError, OSError, BrainBroError):
        parser.exit(1, "Recovery refused. Check the profile scope and pending operations.\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
