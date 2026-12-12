import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { calc, initial } from '../src/domain.ts'

const suite = new URL('../../../docs/v2/acceptance-cases.json', import.meta.url)
const { scenario, cases } = JSON.parse(readFileSync(suite, 'utf8'))
assert.deepEqual(scenario.inputs, initial)
assert.equal(new Set(cases.map((c) => c.id)).size, cases.length)
const executable = cases.filter((c) => c.action === 'calculate')
assert.deepEqual(
  executable.map((c) => c.id),
  ['M01', 'M02', 'M03', 'M04'],
)
for (const { id, input, expect } of executable) {
  test('验收算例 ' + id, () => {
    const run = () => calc({ ...scenario.inputs, ...input })
    if (expect.reject) assert.throws(run, /整数/)
    else {
      const { seats, per, cost } = run()
      assert.deepEqual({ seats, per, cost }, expect)
    }
  })
}
