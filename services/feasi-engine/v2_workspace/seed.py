"""Create disposable synthetic projects in a new private directory, without any external service."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets

from . import assets
from .ledgers import LedgerService, current_facts
from .packs import load_pack
from .storage import Store, Problem, access, uid, require

OWNER = "demo-writer"
ROLES = {
    "demo-editor": "editor",
    "demo-review": "reviewer",
    "demo-approve": "approver",
    "demo-reader": "reader",
}
SIGN = "synthetic-v2.json"
LOGINS = "synthetic-logins.txt"
SCHOOL = """合成学校设计任务书（仅用于软件测试）
办学规模36班
每班人数50人
地上建筑面积28000㎡
总用地面积32000㎡
地上建安单价5500元/㎡
"""
PARK = """合成园区任务书（仅用于软件测试）
厂房数量4栋
每栋建筑面积4900㎡
出租率75%
厂房建安单价3600元/㎡
"""
SAMPLES = (
    (
        "school",
        "青禾实验中学（合成）",
        "edu-school",
        SCHOOL,
        dict(classes=36, size=50, land=32000, area=28000, price=5500),
    ),
    ("conflict", "东桥中学 · 规模待裁定（合成）", "edu-school", SCHOOL, None),
    (
        "park",
        "河湾产业园（合成）",
        "demo-park",
        PARK,
        dict(buildings=4, unit_area=4900, unit_cost=3600, occupancy=75),
    ),
)


def new_project(store, key, name, industry, material, values):
    pack = load_pack(industry)
    project = store.create_project(
        OWNER,
        dict(
            command_id="seed-" + key,
            name=name,
            build_type="新建",
            region="合成地区",
            stage="初中" if industry == "edu-school" else "厂房",
        ),
        pack,
    )
    pid = project["id"]

    def command(**kwargs):
        with store.tx() as db:
            revision = access(db, OWNER, pid)["revision"]
        return dict(command_id=uid(), expected_revision=revision, **kwargs)

    for user, role in ROLES.items():
        store.membership(OWNER, pid, command(user=user, role=role))

    def ingest(kind, title, text):
        return assets.ingest(store, OWNER, pid, command(kind=kind), title, text.encode("utf-8"))

    source = ingest("client", "合成任务书.txt", material)
    if key == "conflict":
        ingest("client", "合成比选意见.txt", "合成比选意见（待裁定）\n办学规模48班")
        with store.tx() as db:
            require(current_facts(db, pid, pack)["classes"]["state"] == "conflict", "班数冲突未识别")
        return pid
    ingest("standard", "合成检索样本.txt", "1.1.1 本样本用于核对原文定位。仅供软件测试，不作为适用规范。")
    with store.tx() as db:
        rows = [c for c in assets.candidates(db, pid) if c["source_id"] == source["source_id"]]
    changes = []
    for field, value in values.items():
        match = [c for c in rows if c["field"] == field and c["value"] == value]
        require(len(match) == 1, f"合成任务书字段 {field} 未唯一匹配，已停止装载")
        changes.append(
            dict(
                field=field,
                candidate_id=match[0]["candidate_id"],
                state="assumed" if field in ("price", "unit_cost", "occupancy") else "confirmed",
            )
        )
    ledger = LedgerService(store)
    proposal = command(changes=changes)
    simulated = ledger.simulate(OWNER, pid, proposal)
    state = ledger.commit(
        OWNER,
        pid,
        {
            **proposal,
            "preview": simulated["preview"],
            "expires": simulated["expires"],
            "note": "仅供隔离测试。单价和出租率按假设试算，其余数据来自合成任务书。",
        },
    )
    require(state["version"] == 1, "合成项目底账版本错误")
    return pid


def private_write(path, text):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(text + "\n")


def seed(directory):
    root = Path(directory).expanduser().resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[3]), "请使用仓库外的空目录")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0, "请使用本人专有的 0700 目录")
    marker = root / SIGN
    if marker.is_file() and not marker.is_symlink():
        require((root / "workbench-v2.sqlite3").is_file(), "合成数据库已移走，请另建空目录")
        require((root / LOGINS).is_file(), "测试身份文件已移走，不会重置账号，请另建空目录")
        return False
    require(not any(root.iterdir()), "只能在全新的空目录装载样本，已有文件保持原样")
    # Exclusive creation is also a guard against two concurrent launches.
    passwords = {user: secrets.token_urlsafe(20) for user in [OWNER, *ROLES]}
    private_write(
        root / LOGINS,
        "仅限本机合成验收。严禁用于真实项目。\n账号\t角色\t密码\n"
        + "\n".join(
            f"{user}\t{ROLES.get(user,'owner')}\t{password}" for user, password in passwords.items()
        ),
    )
    store = Store(root)
    for user, password in passwords.items():
        store.create_user(user, password, first=user == OWNER)
    ids = {spec[0]: new_project(store, *spec) for spec in SAMPLES}
    private_write(marker, json.dumps(dict(synthetic=True, schema=1, projects=ids)))
    return True


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="隔离装载两个学校样本和一个园区样本")
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    try:
        created = seed(args.data)
    except (Problem, OSError) as exc:
        parser.error(str(exc))
    print("已建立 3 个合成项目与 5 个本地身份" if created else "样本已经装载，保留全部现有修改和账号")
    print("本机测试身份文件", args.data.resolve() / LOGINS)


if __name__ == "__main__":
    main()
