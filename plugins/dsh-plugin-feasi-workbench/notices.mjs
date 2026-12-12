// Preserve upstream notices in the single-file preview, including bundled transitive packages.
import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const lock = JSON.parse(readFileSync('package-lock.json', 'utf8'))
const notices = []
for (const [dir, pkg] of Object.entries(lock.packages)) {
  if (!dir || pkg.dev) continue
  const files = readdirSync(dir).filter((file) => /^(licen[sc]e|copyright|notice)([._-]|$)/i.test(file))
  if (!files.length) throw Error('License review needed for ' + dir)
  const heading = dir.split('node_modules/').pop() + ' ' + pkg.version + ' · ' + pkg.license
  notices.push([heading, ...files.map((file) => readFileSync(join(dir, file), 'utf8'))].join('\n'))
}
const text = notices.join('\n\n').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
const html = readFileSync('dist/index.html', 'utf8')
const end = html.lastIndexOf('</body>')
if (end < 0 || !notices.length) throw Error('Missing build or notices')
const section = '<template id="third-party-notices"><pre>' + text + '</pre></template>'
writeFileSync('dist/index.html', html.slice(0, end) + section + html.slice(end))
console.log('License notices included for ' + notices.length + ' dependency entries.')
