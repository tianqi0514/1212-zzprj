"""Run from the installed service directory with .venv/bin/python -B - < verify.py.

The process only addresses a disposable Unix socket and new database in private /tmp.
"""
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote, unquote
from zipfile import ZipFile

from v2_workspace.dsh_server import DSHServer
from v2_workspace.storage import uid


def verify(endpoint):
    class Client(HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(120)
            self.sock.connect(str(endpoint))

    base = "/v2/"

    def send(key, body=None, *, status=200, user="isolated.writer", **headers):
        conn = Client("localhost")
        try:
            conn.request(
                "GET" if body is None else "POST",
                base + key,
                json.dumps(body) if isinstance(body, dict) else body,
                {
                    "X-Feasi-Actor": quote(user),
                    "Host": "localhost",
                    "Origin": "http://localhost",
                    "X-Workbench": "v2",
                    "Content-Type": "application/json",
                    **headers,
                },
            )
            res = conn.getresponse()
            data = res.read()
            if res.status != status:
                raise RuntimeError(key, res.status, data[:250])
            if res.headers.get_content_type() == "application/json":
                return json.loads(data)
            if key.endswith("/preview"):
                return data, json.loads(unquote(res.headers["X-Layout"]))
            return data
        finally:
            conn.close()

    assert send("session")["sso"] is True
    project = send("projects", dict(name="合成验证学校", command_id=uid(), pack_id="edu-school"), status=201)
    assert not send("projects", user="second.user")["projects"]
    base += "projects/" + project["id"] + "/"
    send("workspace", user="second.user", status=404)
    for index, count in enumerate((36, 48)):
        send("sources", f"合成资料\n办学规模{count}班".encode(), **{
            "X-File-Name": quote(f"合成-{index}.txt"),
            "X-Expected-Revision": str(index),
            "X-Command-Id": uid(),
        })
    initial = send("workspace")
    assert initial["facts"]["classes"]["state"] == "conflict"
    ids = {c["value"]: c["candidate_id"] for c in initial["candidates"]}
    for revision, (count, seats, area) in enumerate(((36, 1800, 15.56), (48, 2400, 11.67)), start=2):
        changes = [dict(field="classes", candidate_id=ids[count])]
        if revision == 2:
            changes.extend(dict(field=k, value=v) for k, v in dict(size=50, area=28000, land=32000, price=5500).items())
        proposed = dict(changes=changes, expected_revision=revision)
        trial = send("simulations", proposed)
        vals = trial["after"]["values"]
        assert (vals["seats"], vals["per"], vals["cost"]) == (seats, area, 15400)
        assert send("workspace")["project"]["revision"] == revision
        ledger = send("ledgers", dict(**proposed, command_id=uid(), note="隔离验收", expires=trial["expires"], preview=trial["preview"]))
    send("contracts", dict(expected_revision=4, command_id=uid(), ledger_sha256=ledger["sha256"]))
    data = send("workspace")
    stamp = dict(expected_revision=data["project"]["revision"], command_id=uid(),
                 draft_sha256=data["draft"]["sha256"], audit_sha256=data["audit"]["sha256"])
    send("exports", dict(**stamp, kind="final"), status=409)
    issued = send("exports", dict(**stamp, kind="review"), status=201)
    key = "exports/" + issued["export_id"]
    doc = send(key + "/file")
    with ZipFile(BytesIO(doc)) as z:
        text = z.read("word/document.xml").decode()
        assert "2,400" in text and "11.67" in text and "15,400" in text
    print("PASS DSH socket, accounts, upload, facts, 36→48, approval gate, Word",len(doc),flush=True)
    pdf, meta = send(key + "/preview")
    assert meta["docx_sha256"] == sha256(doc).hexdigest()
    assert meta["pdf_sha256"] == sha256(pdf).hexdigest() and pdf.startswith(b"%PDF-")
    print("PASS PDF",meta["renderer"],meta["pages"],meta["warnings"])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Checks require enabled assertions")
    with TemporaryDirectory(dir="/tmp") as folder:
        root = Path(folder)
        address = root / "run/service.sock"
        with DSHServer(root / "data", address) as service:
            thread = Thread(target=service.serve_forever, daemon=True)
            thread.start()
            try:
                verify(address)
            finally:
                service.shutdown()
                thread.join()
