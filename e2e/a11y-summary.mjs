// Summarise the axe results written by e2e/accessibility.spec.mjs (in .e2e-data/a11y):
// violations per state, by rule id and impact. Usage: node e2e/a11y-summary.mjs [--json out.json]
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = path.join(fileURLToPath(new URL('..', import.meta.url)), '.e2e-data', 'a11y');
const files = readdirSync(dir).filter((f) => f.endsWith('.json')).sort();
const summary = files.map((f) => {
  const r = JSON.parse(readFileSync(path.join(dir, f), 'utf8'));
  return {
    state: r.state,
    axeVersion: r.axeVersion,
    rules: r.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, targets: v.nodes.map((n) => n.target.join(' ')) })),
  };
});

for (const s of summary) {
  const nodes = s.rules.reduce((a, r) => a + r.nodes, 0);
  console.log(`${s.state}: ${s.rules.length} rule(s), ${nodes} node(s)`);
  for (const r of s.rules) console.log(`  ${r.id} [${r.impact}] x${r.nodes}`);
}
const i = process.argv.indexOf('--json');
if (i > 0) writeFileSync(process.argv[i + 1], `${JSON.stringify(summary, null, 2)}\n`);
