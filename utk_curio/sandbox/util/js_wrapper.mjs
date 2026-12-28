// js_wrapper.mjs — static template for JS Computation node execution.
//
// Python nodes need no template: app/worker.py::execute_code and
// isolation/child.py exec their code directly.
// Python reads this file, substitutes seven placeholders in one pass over this
// text alone, then pipes the result to `node --input-type=commonjs` via stdin.
// Placeholders (replaced by Python before execution, never present in the
// running script):
//   DYNAMIC_IMPORTS      : user import statements rewritten as await import() calls
//   INPUTS_JSON          : the inputs, {input_0: ..., input_1: ...}, as a JS literal
//   OWN_FILES            : whose files the run opens, and what a path to one is (util/own_files.py's for_node)
//   INPUT_PARAMS         : the user function's parameters, one per input_k
//   INPUT_ARGS           : what each parameter is called with, its INPUTS_JSON entry
//   USER_CODE            : user code indented 4 spaces (body of an async function)
//   OVERPASS_USER_AGENT  : node_runtime.OVERPASS_USER_AGENT, as a JS string literal
//
// The result is written as a single stdout line with a unique prefix so Python
// can extract it without a temp file.  All other stdout lines are user output.
// The line holds the run's logs first, then its value or its error, each as
// JSON of its own, so Python reads the logs and keeps a list or dict value as
// the JSON written here, without parsing it (worker._js_result).

if (typeof self === 'undefined') globalThis.self = globalThis;

const __origFetch = globalThis.fetch;
globalThis.fetch = (url, opts = {}) => {
  if (typeof url === 'string' && url.includes('overpass-api.de')) {
    opts = { ...opts, headers: { ...opts.headers, 'User-Agent': __OVERPASS_USER_AGENT__ } };
  }
  return __origFetch(url, opts);
};

const __logs = [];
const __origLog = console.log;
console.log = (...args) => {
  __logs.push(args.map(a => typeof a === 'object' ? JSON.stringify(a) : String(a)).join(' '));
  __origLog(...args);
};

// A layer chip (#662), `[!! input_0:table_osm_roads !!]`, is written as
// `curio_layer(input_0, "table_osm_roads", 0)`: the layer of that name among the
// ones the input carries, as a FeatureCollection, found by its name exactly as
// an Autark spec finds it, whatever workspace its table is in. When two
// workspaces hold tables of one name, the name names neither, and the chip
// names one by its key, `<workspace>/<name>` (`autk/<name>` in autk-db's
// default workspace). An input that is exactly one FeatureCollection with no
// layer name (a GeoDataFrame on its own) is that layer. A dict of frames a
// Python node returns gives the frame under the key the chip names. The
// input's circle names it when it is missing. The Python twin, with what an
// input may carry, is util/input_layers.py.
const ambiguousLayerMessage = (slot, layer, keys) =>
  `[!! input_${slot}:${layer} !!]: input_${slot} has a layer ${layer} in more than one workspace: `
  + `${keys.join(', ')}. Name one by its key.`;
const missingLayerMessage = (slot, layer, names) => {
  const has = names.length > 0 ? `Its layers are ${names.join(', ')}.` : 'It carries no named layers.';
  return `[!! input_${slot}:${layer} !!]: input_${slot} has no layer ${layer}. ${has}`;
};
const isPlainObject = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
// A frame as a JavaScript node gets one (js_inputs.to_js_value): a GeoDataFrame
// as a FeatureCollection, a DataFrame as its rows, which the sandbox reads
// back as frames (parsers.js_value_to_saveable_frame).
const isFrameValue = (value) => (isPlainObject(value) && value.type === 'FeatureCollection')
  || (Array.isArray(value) && value.length > 0 && value.every(isPlainObject));
// The layers of a dict of frames, as a Python node returns one: each frame it
// holds, named after its key, as the canvas reads such a dict
// (keyedFramesAsOutputs). Null for anything else: an envelope, a layer record,
// a FeatureCollection, or a JSON dict, which carries no layers.
const keyedLayers = (value) => {
  if (!isPlainObject(value) || 'dataType' in value || isPlainObject(value.geojson) || value.type === 'FeatureCollection') {
    return null;
  }
  const layers = Object.entries(value).filter(([, item]) => isFrameValue(item));
  return layers.length > 0 ? layers : null;
};
// Whether a list is the rows of a DataFrame: objects of one set of keys, none a layer or a dict of layers. A dict of
// tables alone is told from a row by its cells, each a list of objects.
const isRows = (list) => list.every((row) => isPlainObject(row) && !('dataType' in row) && !isPlainObject(row.geojson)
  && row.type !== 'FeatureCollection' && String(Object.keys(row)) === String(Object.keys(list[0]))
  && !Object.values(row).some((cell) => isPlainObject(cell) && cell.type === 'FeatureCollection')
  && !Object.values(row).every(isFrameValue));
// Each thing a value holds, after its key in a dict of frames, else null. In a list, those of an input a Data Pool
// gathered with others stand in its place: the layers an Autark node handed on, and the frames of a dict.
const heldIn = (value) => (Array.isArray(value) && !isRows(value)
  ? value.flatMap((item) => heldIn(item))
  : keyedLayers(value) ?? [[null, value]]);
const curio_layer = (value, layer, slot = 0) => {
  const keyed = keyedLayers(value);
  if (keyed) {
    const found = keyed.find(([key]) => key === layer);
    if (found) return found[1];
    throw new Error(missingLayerMessage(slot, layer, keyed.map(([key]) => key)));
  }
  const items = value && typeof value === 'object' && !Array.isArray(value)
    && value.dataType === 'outputs' && Array.isArray(value.data)
    ? value.data.map((item) => [null, item])
    : heldIn(value);
  const named = [];
  const unnamed = [];
  for (const [key, item] of items) {
    if (!item || typeof item !== 'object') continue;
    let name = key;
    let found = null;
    if (key !== null) {
      found = item;
    } else if ('dataType' in item) {
      name = item.layerName;
      found = item.data;
    } else if (item.geojson && typeof item.geojson === 'object') {
      name = item.name;
      found = item.geojson;
    } else if (item.type === 'FeatureCollection') {
      name = item.name;
      found = item;
    } else {
      continue;
    }
    const workspace = typeof item.workspace === 'string' && item.workspace && item.workspace !== 'autk'
      ? item.workspace
      : null;
    if (typeof name === 'string' && name) named.push([name, workspace, found]);
    else unnamed.push(found);
  }
  // A layer's key, `<workspace>/<name>`, and that of one in the default workspace, `autk/<name>`.
  const keyOf = (name, workspace) => (workspace ? `${workspace}/${name}` : name);
  const workspaceKey = (name, workspace) => `${workspace || 'autk'}/${name}`;
  for (const [name, workspace, found] of named) {
    if (workspaceKey(name, workspace) === layer) return found;
  }
  const same = named.filter(([name]) => name === layer);
  if (same.length === 1) return same[0][2];
  if (same.length > 1) {
    throw new Error(ambiguousLayerMessage(slot, layer, same.map(([name, workspace]) => workspaceKey(name, workspace))));
  }
  if (items.length === 1 && named.length === 0 && unnamed.length === 1) return unnamed[0];
  throw new Error(missingLayerMessage(slot, layer, named.map(([name, workspace]) => keyOf(name, workspace))));
};

// The node's inputs, {input_0: ..., input_1: ...}: each wired circle k is the
// code's input_k (util/input_names.py). An Autark node's data load reads the
// tables of its input here by name (autkDataCompile.ts inputTablesFrom).
const __inputs = __INPUTS_JSON__;
// A path in them to a file of an account that is none of the run's is the same
// place in the first of its own that holds it, as in a Python node's inputs
// (util/own_files.py), asked here, as the account Node runs as.
const __ownFiles = __OWN_FILES__;
const __isFile = (path) => {
  try {
    return require('fs').statSync(path).isFile();
  } catch {
    return false;
  }
};
const __ofAnAccount = new RegExp(__ownFiles.path);
const __ownPath = (path) => {
  const [, users, key, media, place] = __ofAnAccount.exec(path) ?? [];
  if (!place || __ownFiles.accounts.includes(key)) return path;
  return __ownFiles.accounts.map((account) => users + account + media + place).find(__isFile) ?? path;
};
const __unread = __ownFiles.accounts.length > 0 ? [__inputs] : [];
while (__unread.length > 0) {
  const value = __unread.pop();
  for (const key of Object.keys(value)) {
    if (typeof value[key] === 'string') value[key] = __ownPath(value[key]);
    else if (value[key] !== null && typeof value[key] === 'object') __unread.push(value[key]);
  }
}
const __RESULT_PREFIX = '__CURIO_JSON_RESULT__';
// The result line: {"success":...,"logs":[...],"value":...} or, for a run
// that failed, its "error" in the value's place. Each log is text, whatever
// the code put in __logs. An undefined value is written as null.
const __resultLine = (outcome, text) => __RESULT_PREFIX + '{"success":' + (outcome === 'value')
  + ',"logs":' + JSON.stringify(Array.from(__logs, String)) + ',"' + outcome + '":' + text + '}\n';

(async () => {
__DYNAMIC_IMPORTS__
  try {
    const __result = await (async function(__INPUT_PARAMS__) {
__USER_CODE__
    })(__INPUT_ARGS__);
    let __line;
    try {
      const __text = JSON.stringify(__result);
      __line = __resultLine('value', __text === undefined ? 'null' : __text);
    } catch (serErr) {
      __line = __resultLine('error', JSON.stringify('Result not JSON-serializable: ' + serErr.message));
    }
    process.stdout.write(__line, () => process.exit(0));
  } catch (e) {
    process.stdout.write(__resultLine('error', JSON.stringify(e.message + '\n' + (e.stack || ''))), () => process.exit(0));
  }
})();
