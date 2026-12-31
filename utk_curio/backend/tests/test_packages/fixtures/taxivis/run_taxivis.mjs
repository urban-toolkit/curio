// Ask Autark's TaxiVis the questions of cases.json, outside a browser, and write what it answers.
//
//   node run_taxivis.mjs <folder> <libraries>
//
// make_taxivis_fixtures.py beside this file starts it. <folder> holds Autark's files, unchanged, and <libraries> is a
// folder whose node_modules has what they use: esbuild, d3, proj4 and constrainautor. Each query is made with the
// page's own picks, drawings and arrows (selection.ts), and asked by its own engine (engine.ts) in the SQL it writes
// (sql.ts). The one stand-in is the database, which the page starts in the browser: here each SQL text goes out as a
// line of JSON on the standard output, and its rows come back as a line on the standard input.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath, pathToFileURL } from 'node:url';

const [folder, libraries] = process.argv.slice(2).map((path) => resolve(path));
const plan = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'cases.json'), 'utf8'));

// ---------- the page's own files, as one module ----------
// Of autk-db, only the two files that write SQL are taken: the rest starts a browser's database.
writeFileSync(join(folder, 'autk-db-sql.ts'), `
export { selectionSql, regionPredicate } from './autk-db/src/selection-sql';
export type { TableLayout, PlaceColumns, SelectionSqlOptions } from './autk-db/src/selection-sql';
export { filterSql } from './autk-db/src/predicate-sql';
`);
writeFileSync(join(folder, 'entry.ts'), `
export { createWorkspaceState } from './usecases/src/taxivis/state';
export { createSelection } from './usecases/src/taxivis/selection';
export { createEngine } from './usecases/src/taxivis/engine';
`);
const { build } = createRequire(join(libraries, 'package.json'))('esbuild');
await build({
  entryPoints: [join(folder, 'entry.ts')], outfile: join(folder, 'taxivis.mjs'),
  bundle: true, format: 'esm', platform: 'node', target: 'node22', logLevel: 'error',
  nodePaths: [join(libraries, 'node_modules')], loader: { '.wgsl': 'text' }, external: ['@urban-toolkit/autk-map'],
  alias: {
    '@urban-toolkit/autk-core': join(folder, 'autk-core/src/index.ts'),
    '@urban-toolkit/autk-ui': join(folder, 'autk-ui/src/index.ts'),
    '@urban-toolkit/autk-db': join(folder, 'autk-db-sql.ts'),
  },
});
const { createWorkspaceState, createSelection, createEngine } = await import(pathToFileURL(join(folder, 'taxivis.mjs')).href);

// ---------- the database ----------
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
async function ask(sql, table = null) {
  process.stdout.write(JSON.stringify({ sql, table }) + '\n');
  return JSON.parse((await lines.next()).value);
}
const db = { rawQuery: ({ query, output }) => ask(query, output.type === 'CREATE_TABLE' ? output.tableName : null) };

// ---------- the page's state, as it stands once its data is loaded ----------
const data = (name) => JSON.parse(readFileSync(join(folder, 'usecases/public/data/taxivis', name), 'utf8'));
const hoods = data('neighborhoods.geojson'), meta = data('trips-2013-01-1pct.meta.json');
const wall = (text) => Date.parse(`${text}:00Z`) / 1000;

function workspace(window) {
  const status = { textContent: '', classList: { toggle() {} } };
  const state = createWorkspaceState({ querySelector: () => status });
  const on = (count, list) => Array.from({ length: count }, (_, i) => !list || list.includes(i));
  Object.assign(state.S, {
    db, meta, hoods, rawHoods: hoods, hoodNames: hoods.features.map((f) => f.properties.name),
    domain: [wall('2013-01-01T00:00'), wall('2013-02-01T00:00')], showMode: 'hoods', mapEndpoints: 'pickup',
    time: { win: { start: wall(window.from), end: wall(window.to) }, rec: { days: on(7, window.days), hours: on(24, window.hours) } },
  });
  return { state, status };
}

/** Makes each query as a person does: a click on a neighborhood, a drawn region, an arrow. Shift adds to the query. */
function makeQueries({ state, status }, wanted) {
  const act = createSelection(state);
  for (const want of wanted) {
    const query = state.newQuery();
    state.S.shiftDown = false;
    const gesture = (go) => { go(); state.S.shiftDown = true; };
    for (const name of want.places ?? []) gesture(() => act.toggleHood(hoods.features.find((f) => f.properties.name === name).properties.id));
    for (const name of want.draw ?? []) gesture(() => act.addPolygon(plan.regions[name]));
    for (const [from, to] of want.arrows ?? []) gesture(() => act.addArrow(plan.inside[from], plan.inside[to]));
    if (want.role) query.role = want.role;
    const made = query.sel.places.length + query.sel.flows.length;
    if (made !== [want.places, want.draw, want.arrows].reduce((sum, list) => sum + (list?.length ?? 0), 0)) throw new Error(status.textContent);
  }
}

// ---------- the answers ----------
const digest = (ids) => createHash('sha256').update(ids.join(',')).digest('hex').slice(0, 16);
const answers = [], hours = [];
for (const one of plan.cases) {
  for (const [turn, when] of one.windows.entries()) {
    const page = workspace(plan.windows[when]);
    makeQueries(page, one.queries);
    if (one.measure) page.state.S.measure = one.measure;
    const engine = createEngine(page.state);
    const starts = await engine.runQueries(() => false);
    page.state.S.mapEndpoints = 'dropoff';
    const ends = await engine.runMapQueries(starts, () => false);
    for (const [query, answer] of starts.entries()) {
      const ids = (await ask(`SELECT id FROM trips WHERE ${answer.mapWhere} ORDER BY id`)).map((row) => row.id);
      if (ids.length !== answer.count) throw new Error('the ids and the count differ');
      const by = (result) => Object.fromEntries(result.hoods.sort((a, b) => a[0] - b[0]));
      answers.push({ case: one.name, window: when, query, trips: answer.count, digest: digest(ids), starts: by(answer), ends: by(ends[query]) });
      // The page's time series covers the whole month, whatever the window. Here it is a value for each hour of it.
      if (turn === 0) {
        const month = Array(744).fill(null);
        for (const [at, value] of answer.series) month[(at - page.state.S.domain[0]) / 3600] = value;
        hours.push({ case: one.name, query, measure: page.state.S.measure, month });
      }
    }
  }
}
process.stdout.write(JSON.stringify({ answers, hours }) + '\n', () => process.exit(0));
