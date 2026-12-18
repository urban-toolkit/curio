const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const {createHash} = require('node:crypto');
const {classification} = require('./classification.cjs');

const source = __dirname;
if (!process.argv[2] || !process.argv[3]) throw Error('Usage: node build.cjs NEW_OUTPUT_DIRECTORY EVIDENCE_DIRECTORY [CURIO_FRONTEND] [CITY]');
const output = path.resolve(process.argv[2]);
if (fs.existsSync(output) && fs.readdirSync(output).length) throw Error('Use a new or empty output directory.');
const frontend = path.resolve(process.argv[4] || path.join(source, '../../../utk_curio/frontend/urban-workflows'));
const localRequire = createRequire(path.join(frontend, 'package.json'));
const webpack = localRequire('webpack');

// Only allow listed inputs into the package. Everything else in the study directory stays private.
const evidence = path.resolve(process.argv[3]);
const read = name => JSON.parse(fs.readFileSync(path.join(evidence, name), 'utf8'));
const manifest = read('candidate-provenance.json');
const withMorphology = fs.existsSync(path.join(evidence,'morphology-metrics.json'));
const morphology = read(withMorphology ? 'morphology-metrics.json' : 'baseline-metrics.json');
if (withMorphology === (morphology.method.baselineOnly === true)) throw Error('Check the measurements file and method.');
const caseIds = Object.keys(manifest.cases);
const validId = value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,126}$/.test(value) && !Object.hasOwn(Object.prototype,value);
if (!validId(manifest.packet) || !validId(manifest.baselineRunId) || !caseIds.length ||
    new Set(caseIds.map(id => manifest.cases[id].tileId)).size !== caseIds.length) {
  throw Error('Supply a packet ID, run ID and distinct tiles.');
}
for (const [id, row] of Object.entries(manifest.cases)) {
  if (!validId(id) || !/^\d+_\d+$/.test(row.tileId) ||
      row.tileId.split('_').some(s => +s < 1 || +s >= 2**19 - 1) ||
      !Array.isArray(row.anchorPixel) || row.anchorPixel.length !== 2 ||
      row.anchorPixel.some(x => !Number.isFinite(x) || x < 128 || x >= 384) ||
      !Array.isArray(row.cropBoundsLonLat) || row.cropBoundsLonLat.length !== 4 ||
      !row.cropBoundsLonLat.every(Number.isFinite)) throw Error('Invalid location for case ' + id);
}

const subset = ids => Array.isArray(ids) && new Set(ids).size === ids.length && ids.every(id => caseIds.includes(id));
const text = field => typeof field === 'string' && field.trim().length > 0;
const raw = fs.existsSync(path.join(evidence,'agent-report.json')) ? read('agent-report.json') : null;
const projection = fs.existsSync(path.join(evidence,'tile-classification.json'))
  ? classification(read('tile-classification.json'), manifest, morphology, raw, validId) : undefined;
let report = null;
if (raw) {
  if (raw.runId !== manifest.baselineRunId || !text(raw.status) || !subset(raw.auditIds) || !raw.auditIds.length ||
      !Array.isArray(raw.candidates) || new Set(raw.candidates.map(c => c.id)).size !== raw.candidates.length ||
      raw.candidates.some(c => !validId(c.id) || !text(c.title) || !text(c.condition) || !text(c.discrepancy)
        || (!projection && !subset(c.caseIds)) || !c.caseIds.length || !Number.isInteger(c.blocks) || c.blocks < 1 || c.blocks > c.caseIds.length)) {
    throw Error('Agent report requires a matching baseline, a nonempty audit subset and valid candidate support.');
  }
  for (const {comparison} of raw.candidates) {
    if (comparison === undefined) continue;
    if (!comparison || !Number.isInteger(comparison.pairs) || comparison.pairs < 1 ||
        ![comparison.with, comparison.without].every(n => Number.isInteger(n) && n >= 0 && n <= comparison.pairs)) {
      throw Error('Invalid matched comparison counts.');
    }
  }
  report = {runId: raw.runId, status: raw.status, auditIds: raw.auditIds, tiles: projection?.rows,
    candidates: raw.candidates.map(({id,title,condition,discrepancy,caseIds,blocks,comparison}) =>
      ({id,title,condition,discrepancy,caseIds,blocks,flaggedCaseIds: projection?.flaggedIds(id),comparison: comparison &&
        {with:comparison.with, without:comparison.without, pairs:comparison.pairs}}))};
  report.digest = createHash('sha256').update(JSON.stringify(report)).digest('hex');
}
const cards = !report && fs.existsSync(path.join(evidence,'candidate-cards.json'))
  ? read('candidate-cards.json') : {cases:[],cards:[]};
const coverageFields = ['plaza', 'walkway', 'meander', 'fragmented', 'roadway', 'vegetation', 'roadMark'];
if (morphology.packet !== manifest.packet || morphology.baselineRunId !== manifest.baselineRunId
    || morphology.method.confidenceMaximumByteExclusive !== 200
    || morphology.cases.length !== caseIds.length || new Set(morphology.cases.map(row => row.caseId)).size !== caseIds.length
    || morphology.cases.some(row => manifest.cases[row.caseId]?.tileId !== row.tileId
      || (withMorphology ? coverageFields.some(key => !Number.isFinite(row[key]) || row[key] < 0 || row[key] > 1)
        : !Number.isInteger(row.sidewalkPixels) || row.sidewalkPixels < 0 || row.sidewalkPixels > 65536)
      || row.confidenceValidPixels !== 65_536 || !Number.isInteger(row.uncertainPixels)
      || row.uncertainPixels < 0 || row.uncertainPixels > row.confidenceValidPixels)) {
  throw Error('The aerial morphology measurements must match the frozen cases and Tile2Net run.');
}
const verified = [];
for (const [id, entry] of Object.entries(manifest.cases)) {
  for (const layer of ['aerial', 'mask', 'network', 'combined']) {
    const file = id + '-' + layer + '.jpg';
    const image = path.join(evidence, file);
    if (!fs.existsSync(image)) throw Error('Missing ' + file + '. Pass the local evidence folder as the second build argument.');
    if (createHash('sha256').update(fs.readFileSync(image)).digest('hex') !== entry.sha256[layer]) {
      throw Error('The local image differs from the frozen evidence: ' + file);
    }
    verified.push(file);
  }
}
const city = process.argv[5];
const packageManifest = require('./manifest.json');
if (city) {
  if (!/^[a-z][a-z0-9-]{0,61}[a-z0-9]$/.test(city)) throw Error('Invalid city ID.');
  packageManifest.id += '.' + city;
  packageManifest.name += ' · ' + city;
  packageManifest.templates[0].behavior = packageManifest.id + '/review';
}
fs.mkdirSync(output, {recursive: true});
fs.writeFileSync(path.join(output, 'manifest.json'), JSON.stringify(packageManifest, null, 2));
const files = path.join(output, 'sources');
fs.mkdirSync(path.join(files, 'evidence'), {recursive:true});
for (const file of fs.readdirSync(path.join(source, 'sources'))) {
  if (/\.tsx?$/.test(file)) fs.copyFileSync(path.join(source, 'sources', file),path.join(files,file));
}
for (const [name, value] of Object.entries({
  'candidate-provenance': manifest, 'morphology-metrics': morphology, 'candidate-cards': cards, 'agent-report': report,
})) fs.writeFileSync(path.join(files,'evidence',name+'.json'),JSON.stringify(value));
for (const file of verified) fs.copyFileSync(path.join(evidence,file),path.join(files,'evidence',file));

webpack({
  mode: 'production',
  entry: path.join(files, 'index.tsx'),
  output: {path: path.join(output, 'scripts'), filename: 'behaviors.js'},
  externalsType: 'window',
  externals: {react: 'React'},
  resolve: {extensions: ['.tsx', '.ts']},
  module: {
    rules: [{
      test: /\.(ts|tsx)$/,
      use: {
        loader: localRequire.resolve('babel-loader'),
        options: {
          babelrc: false,
          configFile: false,
          presets: ['@babel/preset-env', '@babel/preset-react', '@babel/preset-typescript']
            .map(name => localRequire.resolve(name)),
        },
      },
    }],
  },
}, (error, stats) => {
  if (error) { console.error(error); process.exitCode = 1; return; }
  if (stats.hasErrors()) { console.error(stats.toString('errors-only')); process.exitCode = 1; return; }
  console.log(path.join(output, 'scripts', 'behaviors.js'));
});
