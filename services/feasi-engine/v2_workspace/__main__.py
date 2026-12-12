"""Run using python3.11 -B -m v2_workspace from services/feasi-engine."""
import argparse
from getpass import getpass
import os
from pathlib import Path

from .storage import Store, Problem


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="推演写作 2.0 本地项目服务")
    parser.add_argument("--data", type=Path, default=Path.home() / ".feasi-v2")
    parser.add_argument("--port", type=int, default=4182)
    parser.add_argument("--add-user", metavar="USER", help="本地新增用户，密码从终端读取")
    parser.add_argument("--models", action="store_true", help="启用已另行授权的模型配置")
    args = parser.parse_args()
    if args.data.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
        parser.error("请使用仓库外的独立数据目录")
    store = Store(args.data)
    if args.add_user:
        password = getpass("新密码（10 至 128 位）：")
        if password != getpass("确认密码："):
            parser.error("两次密码不一致")
        try:
            store.create_user(args.add_user, password)
        except Problem as e:
            parser.error(str(e))
        print("已创建本地账号")
        return
    from .httpd import Server

    with Server(store, args.port, models=args.models) as server:
        print(f"推演写作 2.0  http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
