// Records what Autark's building-massing.ts gives for the cases of input.json.
//
//     node record.mjs <a checkout of urban-toolkit/autark, with its node_modules>
//
// It runs the code Autark's pages of Urbane and Shadow Accrual Maps share,
// usecases/src/shared/building-massing.ts, unchanged: buildMassingFeature, with
// the two helpers it takes from autk-core. All three are read from git at commit
// 12fb678011d, so what the checkout has on disk does not matter. Its
// node_modules give polyclip-ts, which cuts the shapes, and TypeScript, each at
// the version that commit's package-lock.json names.
//
// It writes output.json beside itself: for each case the feature the original
// gives, and for each design it refuses, its words. test_building_proposals_package.py
// holds Stack Blocks to it. Recorded on 2026-12-26 with Node 26.4.0.

import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const COMMIT = '12fb678011d';
const MASSING = 'usecases/src/shared/building-massing.ts';
const PINNED = { 'polyclip-ts': '0.16.8', typescript: '6.0.3' };

const checkout = path.resolve(process.argv[2] ?? '.');
const fromCheckout = path.join(checkout, 'package.json');
for (const [library, version] of Object.entries(PINNED)) {
  const held = JSON.parse(readFileSync(path.join(checkout, 'node_modules', library, 'package.json'), 'utf8')).version;
  if (held !== version) throw new Error(`The checkout holds ${library} ${held}, and the commit pins ${version}.`);
}
const ts = createRequire(fromCheckout)('typescript');

/** Autark's files are named here by their path in its repository, after this scheme. */
const AUTARK = 'autark:/';
/** What building-massing.ts imports of autk-core, from the files that define it. */
const CORE = `
export { computeBoundingBox } from '${AUTARK}autk-core/src/utils-geojson.ts';
export { resolveBuildingParts } from '${AUTARK}autk-core/src/building-feature.ts';
`;

/** The TypeScript of Autark's *file* at the commit, as JavaScript. */
function atTheCommit(file) {
  const source = execFileSync('git', ['-C', checkout, 'show', `${COMMIT}:${file}`], { encoding: 'utf8' });
  const { ESNext } = ts.ModuleKind;
  return ts.transpileModule(source, { compilerOptions: { module: ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
}

registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith(AUTARK)) return { url: specifier, shortCircuit: true };
    if (!context.parentURL?.startsWith(AUTARK)) return next(specifier, context);
    if (specifier === '@urban-toolkit/autk-core') return { url: `${AUTARK}core`, shortCircuit: true };
    if (specifier.startsWith('.')) {
      const folder = path.posix.dirname(context.parentURL.slice(AUTARK.length));
      return { url: `${AUTARK}${path.posix.join(folder, specifier)}.ts`, shortCircuit: true };
    }
    return next(specifier, { ...context, parentURL: pathToFileURL(fromCheckout).href });
  },
  load(url, context, next) {
    if (!url.startsWith(AUTARK)) return next(url, context);
    const file = url.slice(AUTARK.length);
    return { format: 'module', source: file === 'core' ? CORE : atTheCommit(file), shortCircuit: true };
  },
});

const { buildMassingFeature } = await import(`${AUTARK}${MASSING}`);
const here = (name) => new URL(name, import.meta.url);
const { cases, refusals } = JSON.parse(readFileSync(here('input.json'), 'utf8'));

const blocksOf = (rows) => rows.map(([height, width, depth]) => ({ height, width, depth }));
const output = { source: MASSING, commit: COMMIT, cases: {}, refusals: {} };
for (const { name, building, blocks } of cases) output.cases[name] = buildMassingFeature(building, blocksOf(blocks));
for (const { name, building, blocks } of refusals) {
  try {
    buildMassingFeature(building, blocksOf(blocks));
  } catch (error) {
    output.refusals[name] = error.message;
    continue;
  }
  throw new Error(`The original takes ${name}.`);
}
writeFileSync(here('output.json'), `${JSON.stringify(output, null, 1)}\n`);
console.log(`Recorded ${cases.length} designs and ${refusals.length} refusals.`);
