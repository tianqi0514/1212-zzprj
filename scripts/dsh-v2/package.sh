#!/usr/bin/env bash
# Run from a clean checkout after npm ci. No runtime project, login, or legacy files.
set -euo pipefail
cd "$(dirname "$0")/../.."
origin=${1:?Provide the DSH origin without a trailing slash}
dest=${2:?Provide an absolute empty directory outside the repository}
export npm_config_loglevel=error
plugin=plugins/dsh-plugin-feasi-workbench
python3 - "$dest" <<'PY'
import sys
from pathlib import Path
d = Path(sys.argv[1])
if not d.is_absolute() or d.resolve().is_relative_to(Path.cwd()) or (d.exists() and any(d.iterdir())):
    raise SystemExit("请提供仓库外新的绝对路径")
d.mkdir(parents=True, mode=0o700, exist_ok=True)
PY
(cd "$plugin" && npm run build)
mkdir -p "$dest/$plugin/dist" "$dest/$plugin/dsh"
cp "$plugin/dist/index.html" "$dest/$plugin/dist/"
cp "$plugin"/dsh/{package.json,index.js,client.js,server.js,README.md} "$dest/$plugin/dsh/"
(
  cd "$dest/$plugin/dsh"
  node --input-type=module - "$origin" <<'JS'
import { serverRoutes } from './server.js'
import { writeFileSync } from 'node:fs'
const origin = process.argv[2]
serverRoutes(origin)
writeFileSync('cordis.patch.yml', [
  '- insert:', '    - id: feasi-workbench-v2', '      name: dsh-plugin-feasi-workbench',
  '      config:', '        mode: server', '        publicOrigin: ' + JSON.stringify(origin), ''
].join('\n'))
JS
  npm pack --ignore-scripts --silent --pack-destination ..
)
cp scripts/dsh-v2/feasi-workbench-v2.service.in "$dest/"
python3 - "$dest" <<'PY'
import hashlib, sys, shutil, tarfile
from pathlib import Path
dest = Path(sys.argv[1])
source = Path('services/feasi-engine')
target = dest / 'services/feasi-workbench-v2'
for group in ('v2_workspace','v2_knowledge','v2_harness','v2_publish','v2_schema'):
    for p in sorted((source / group).rglob('*')):
        if p.suffix not in ('.py','.sql','.json') or p.name.startswith(('test_','acceptance','benchmark','seed','legacy')): continue
        if p.suffix=='.json' and 'industry' not in p.parts: continue
        if p.is_symlink(): raise SystemExit('拒绝打包链接')
        out = target / p.relative_to(source)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p,out)
files = sorted(p for p in dest.rglob('*') if p.is_file())
(dest/'sha256.txt').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.relative_to(dest).as_posix()+'\n' for p in files))
with tarfile.open(dest/'feasi-v2.tar.gz','w:gz',format=tarfile.PAX_FORMAT) as tar:
    for p in [*files, dest/'sha256.txt']:
        tar.add(p, arcname=str(p.relative_to(dest)),recursive=False)
print('SHA-256',hashlib.sha256((dest/'feasi-v2.tar.gz').read_bytes()).hexdigest())
PY
