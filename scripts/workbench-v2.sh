#!/usr/bin/env bash
# Local service lifecycle. No dotenv, global package installations, or port-based process termination.
set -euo pipefail
umask 077
repo="$(cd "$(dirname "$0")/.." && pwd -P)"
engine="$repo/services/feasi-engine"
plugin="$repo/plugins/dsh-plugin-feasi-workbench"
data="${FEASI_V2_DATA:-$HOME/.feasi-v2}"
env_dir="${FEASI_V2_ENV:-$HOME/.local/share/feasi-workbench/python311}"
base_python="${PYTHON:-python3.11}"
python_bin="$base_python"
if [[ -x "$env_dir/bin/python" ]]; then python_bin="$env_dir/bin/python"; fi
usage() {
    cat <<'HELP'
bash scripts/workbench-v2.sh install | doctor | seed | start [--models] | status | stop | add-user USER | rehearse NEW_DIR
FEASI_V2_DATA   仓库外的私有数据目录，默认 ~/.feasi-v2
FEASI_V2_ENV    独立虚拟环境，默认 ~/.local/share/feasi-workbench/python311
FEASI_V2_PORT   默认 4182，指定 0 自动分配
模型默认关闭。请勿在合成项目中启用外部模型。
HELP
}
op="${1:-help}"
if [[ $# -gt 0 ]]; then shift; fi
case "$op" in
    help|-h|--help) usage; exit 0 ;;
    install|doctor|seed|status|stop) [[ $# -eq 0 ]] || { usage; exit 2; } ;;
    start) [[ $# -eq 0 || ( $# -eq 1 && "$1" == "--models" ) ]] || { usage; exit 2; } ;;
    add-user|rehearse) [[ $# -eq 1 ]] || { usage; exit 2; } ;;
    *) usage; exit 2 ;;
esac
if [[ "$op" == rehearse && "$1" != /* ]]; then
    echo "恢复路径请使用绝对路径" >&2; exit 2
fi
if [[ "$data" != /* || "$env_dir" != /* ]]; then
    echo "数据和虚拟环境目录请使用绝对路径" >&2; exit 2
fi
if [[ "$op" == install ]]; then python_bin="$base_python"; fi
"$python_bin" -B - "$repo" "$env_dir" "$data" <<'PY'
from pathlib import Path
import sqlite3, sys
if sys.version_info[:2] != (3,11):
    raise SystemExit("请使用 Python 3.11 并指定 PYTHON")
with sqlite3.connect(":memory:") as db:
    if db.execute("SELECT json_valid('{}')").fetchone() != (1,):
        raise SystemExit("需要 SQLite JSON 支持")
repo, env, data = (Path(p).resolve() for p in sys.argv[1:])
for a,b in ((repo,env),(repo,data),(env,data)):
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise SystemExit("代码、虚拟环境和数据目录需要相互独立")
PY
export npm_config_loglevel=error
case "$op" in
    install)
        node -e 'const [major,minor]=process.versions.node.split(".").map(Number); if(major<22 || major===22 && minor<19) throw Error("需要 Node 22.19 以上，建议 24")'
        if [[ ! -e "$env_dir" || ( -d "$env_dir" && -z "$(ls -A "$env_dir")" ) ]]; then
            "$base_python" -B -m venv "$env_dir"
        elif [[ ! -f "$env_dir/pyvenv.cfg" || ! -x "$env_dir/bin/python" ]]; then
            echo "请使用尚不存在的 FEASI_V2_ENV 目录或已有专用 venv" >&2; exit 2
        fi
        python_bin="$env_dir/bin/python"
        "$python_bin" -B -c 'import sys; sys.exit(0 if sys.version_info[:2]==(3,11) and sys.prefix!=sys.base_prefix else "需要专用 Python 3.11 venv")'
        "$python_bin" -B -m pip install --quiet --disable-pip-version-check --no-input --only-binary=:all: 'Pillow==12.3.0'
        (
            cd "$plugin"
            if [[ -d node_modules && -n "$(ls -A node_modules)" ]]; then
                npm ls --depth=0 >/dev/null || { echo "依赖与锁文件不匹配，请在新检出目录安装" >&2; exit 1; }
            else
                npm ci --no-fund --no-audit --prefer-offline --ignore-scripts
            fi
            npm run build
        )
        echo "已完成构建。虚拟环境 $env_dir"
        exit 0 ;;
    doctor)
        "$python_bin" -B - "$plugin" <<'PY'
import importlib.util, sys, sqlite3, shutil
from pathlib import Path
print("Python",sys.version.split()[0],"SQLite",sqlite3.sqlite_version,"JSON 可用")
print("前端构建", "就绪" if (Path(sys.argv[1])/"dist/index.html").is_file() else "待安装")
print("图片校验 Pillow","可用" if importlib.util.find_spec("PIL") else "未安装")
for name in ("node","npm","openssl","pdfinfo","pdftotext","pdftoppm","swift" if sys.platform=="darwin" else "tesseract"):
    print(name,shutil.which(name) or "未检测到")
PY
        exit 0 ;;
    seed)
        cd "$engine"; exec "$python_bin" -B -m v2_workspace.seed --data "$data" ;;
    add-user)
        cd "$engine"; exec "$python_bin" -B -m v2_workspace --data "$data" --add-user "$1" ;;
esac

cd "$engine"
exec "$python_bin" -B - "$op" "$data" "${FEASI_V2_PORT:-4182}" "${1:-}" <<'PY'
import fcntl, hashlib, http.client, json, os, re, selectors, signal, subprocess, sys, time
from pathlib import Path
from tempfile import NamedTemporaryFile

op, path, requested, option = sys.argv[1:]
model_flag = option if op=="start" else ""
root=Path(path).resolve()
def stopped():
    print("当前数据目录的服务未启动")
    sys.exit(0 if op=="stop" else 3)

if op in ("status","stop") and not (root/".workbench-control/state.json").is_file():
    stopped()
if op=="rehearse" and not (root/"synthetic-v2.json").is_file():
    sys.exit("该命令仅演练 seed 建立的合成项目")
root.mkdir(mode=0o700,parents=True,exist_ok=True)
control=root/".workbench-control"
control.mkdir(mode=0o700,exist_ok=True)
for directory in (root,control):
    if directory.is_symlink() or directory.stat().st_uid!=os.getuid() or directory.stat().st_mode & 0o077:
        sys.exit("请指定当前用户专有的 0700 数据目录")
lock=os.open(control/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
fcntl.flock(lock,fcntl.LOCK_EX)
record=control/"state.json"
if record.is_symlink():
    sys.exit("服务记录不允许使用符号链接")

def identity(pid):
    if type(pid) is not int or pid<=1:
        return None
    result=subprocess.run(["ps","-ww","-p",str(pid),"-o","uid=","-o","lstart=","-o","command="],
                          capture_output=True,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"})
    row=result.stdout.strip()
    if (result.returncode or not row or row.split()[0]!=str(os.getuid()).encode()
          or b" -m v2_workspace --data "+os.fsencode(root)+b" --port " not in row):
        return None
    return hashlib.sha256(row).hexdigest()

def healthy(port):
    if type(port) is not int or not 1<=port<=65535:
        return False
    client=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        client.request("GET","/v2/health")
        response=client.getresponse()
        return response.status==200 and json.loads(response.read(4096))=={"ok":True}
    except (OSError,ValueError,http.client.HTTPException):
        return False
    finally:
        client.close()

def describe(state):
    print("http://127.0.0.1:"+str(state["port"]), "PID",state["pid"],
          "已选择读取授权模型配置" if state.get("models") else "外部模型关闭")

def save(info):
    with NamedTemporaryFile(mode="w",dir=control,delete=False) as target:
        json.dump(info,target)
        target.flush()
        os.fsync(target.fileno())
    os.replace(target.name,record)

state=json.loads(record.read_text("utf-8")) if record.is_file() else {}
pid=state.get("pid")
if pid and state.get("identity") and identity(pid)==state["identity"]:
    if op=="rehearse":
        sys.exit("请先停止合成演练服务")
    if op=="stop":
        os.kill(pid,signal.SIGINT)
        for _ in range(100):
            time.sleep(0.1)
            if identity(pid)!=state["identity"]:
                save({})
                print("服务已停止，数据已保留")
                sys.exit(0)
        sys.exit("服务仍在退出，请稍后检查状态。未强行终止进程")
    if not healthy(state["port"]):
        sys.exit("服务进程存在，健康检查失败。请检查独立数据目录中的日志")
    describe(state)
    if op=="start" and (state.get("models")!=bool(model_flag) or state.get("requested")!=requested):
        sys.exit("当前服务配置不同，请先停止再重新启动")
    sys.exit(0)

if op=="rehearse":
    from tempfile import TemporaryDirectory
    from v2_workspace.legacy_backup import backup,restore,key,verify,NEW
    target=Path(option).expanduser().resolve()
    if (target.exists() or target.is_relative_to(root) or target.is_relative_to(Path.cwd().parents[1])
            or not target.parent.is_dir()):
        sys.exit("请使用代码和源数据目录外的新路径，并确保父目录存在")
    with TemporaryDirectory(dir=target.parent) as tmp:
        bundle=Path(tmp)/"bundle"
        secret=key()
        info=backup(root,bundle,secret,database=NEW)
        restore(bundle,target,secret)
        verify(target,info)
    with (target/"synthetic-v2.json").open("x",encoding="utf-8") as out:
        json.dump(dict(synthetic=True,restored=True),out)
    print("合成副本已恢复并比对",len(info["rows"]),"个项目，",len(info["files"]),"个文件")
    print("恢复路径",target)
    sys.exit(0)
if op!="start":
    if pid:
        print("未匹配到原服务进程，不向其他进程发送信号")
    stopped()
if not re.fullmatch("[0-9]{1,5}",requested) or not 0<=int(requested)<=65535:
    sys.exit("端口必须是 0 至 65535 的整数")
if model_flag and (root/"synthetic-v2.json").exists():
    sys.exit("合成演练请保持模型关闭")
if not (Path.cwd().parents[1]/"plugins/dsh-plugin-feasi-workbench/dist/index.html").is_file():
    sys.exit("请先执行 install 构建工作台")
args=[sys.executable,"-B","-m","v2_workspace","--data",str(root),"--port",requested]
if model_flag:
    args.append(model_flag)
log=control/"service.log"
fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"ab") as errors:
    child=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=errors,
                           start_new_session=True,close_fds=True)
try:
    with selectors.DefaultSelector() as watcher:
        watcher.register(child.stdout, selectors.EVENT_READ)
        if not watcher.select(25):
            sys.exit("启动超时，请检查 "+str(log))
    message=child.stdout.readline(256)
    match=re.search(rb"http://127\.0\.0\.1:(\d+)",message)
    token=identity(child.pid)
    if not match or not token or not healthy(int(match[1])) or child.poll() is not None:
        sys.exit("启动失败，请检查端口、迁移和 "+str(log))
    state=dict(pid=child.pid,identity=token,port=int(match[1]),requested=requested,models=bool(model_flag))
    save(state)
except BaseException:
    if child.poll() is None:
        child.terminate()
    raise
describe(state)
PY
