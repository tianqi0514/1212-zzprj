"""Prepare an unsigned, synthetic book in the browser test's new temporary directory."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import gettempdir

from .ledgers import LedgerService
from .packs import load_pack
from .storage import Store, uid
from .test_release import Scenario


class BrowserBook(Scenario):
    def __init__(self, directory, credentials):
        self.author = "synthetic-writer"
        members = {
            "synthetic-review": "reviewer",
            "synthetic-approve": "approver",
            "synthetic-reader": "reader",
        }
        if set(credentials) != {self.author, *members}:
            raise ValueError("Expected only synthetic test accounts")
        self.store = Store(directory)
        self.service = LedgerService(self.store)
        self.pack = load_pack("edu-school")
        self.store.create_user(self.author, credentials[self.author], first=True)
        self.pid = self.store.create_project(
            self.author, {"name": "合成全书签署测试", "command_id": uid()}, self.pack
        )["id"]
        for user, role in members.items():
            self.store.create_user(user, credentials[user])
            self.store.membership(self.author, self.pid, self.command(user=user, role=role))


def main():
    target = Path(sys.argv[1])
    if (
        target.is_symlink()
        or target.resolve().parent != Path(gettempdir()).resolve()
        or not target.name.startswith("workbench-approval-")
        or any(target.iterdir())
    ):
        raise ValueError("Expected a fresh, empty temporary directory")
    app = BrowserBook(target, json.load(sys.stdin))
    app.seed(complete=True)
    app.write_book()
    audit = app.get()
    if (
        audit.review
        or audit.approval
        or app.files()
        or any(s.status == "ready" for s in audit.draft.sections)
    ):
        raise RuntimeError("The browser must perform every submission, review and approval")


if __name__ == "__main__":
    main()
