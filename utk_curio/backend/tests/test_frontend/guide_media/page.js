// The guide recorder's display check page logic (check.py). It records what the
// check reads back (fonts, the WebGPU adapter, WebGL's renderer, the last
// pointer position, the drag's events) in window.__check and draws nothing
// over the page.
(() => {
  'use strict';

  const now = () => performance.timeOrigin + performance.now();
  const state = {
    ready: false,
    error: null,
    fonts: {},
    fontFaces: [],
    gpu: { api: 'gpu' in navigator, adapter: false, attempts: 0, drawn: false },
    webgl: null,
    pointer: null,
    dragLog: [],
    drops: [],
    clicks: 0,
  };
  window.__check = state;

  // Where the page last saw the pointer, in CSS pixels: the check moves the
  // real pointer and reads this to map screen pixels to the page's.
  const onPointer = (e) => {
    state.pointer = { x: e.clientX, y: e.clientY, t: now(), type: e.type };
  };
  for (const type of ['pointermove', 'mousemove', 'dragover']) {
    window.addEventListener(type, onPointer, { capture: true, passive: true });
  }

  const logDrag = (type, e, extra) => {
    state.dragLog.push({ type, t: now(), x: e.clientX, y: e.clientY, ...(extra || {}) });
  };

  // The tile sets its data as Curio's palette tiles do (BuiltinPaletteDropdown).
  const tile = document.getElementById('tile');
  tile.addEventListener('dragstart', (e) => {
    e.dataTransfer.setData('application/reactflow', tile.dataset.name);
    e.dataTransfer.effectAllowed = 'move';
    logDrag('dragstart', e);
  });
  tile.addEventListener('dragend', (e) => {
    logDrag('dragend', e, { dropEffect: e.dataTransfer ? e.dataTransfer.dropEffect : null });
  });

  const drop = document.getElementById('drop');
  const dropLabel = drop.querySelector('.label');
  drop.addEventListener('dragenter', (e) => {
    e.preventDefault();
    drop.classList.add('over');
    logDrag('dragenter', e);
  });
  drop.addEventListener('dragover', (e) => {
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
  });
  drop.addEventListener('dragleave', (e) => {
    drop.classList.remove('over');
    logDrag('dragleave', e);
  });
  drop.addEventListener('drop', (e) => {
    e.preventDefault();
    drop.classList.remove('over');
    const name = e.dataTransfer ? e.dataTransfer.getData('application/reactflow') : '';
    dropLabel.textContent = name ? `Dropped: ${name}` : 'Dropped: (no data)';
    state.drops.push({ name, t: now(), x: e.clientX, y: e.clientY });
    logDrag('drop', e, { name });
  });

  const button = document.getElementById('hand-button');
  button.addEventListener('click', () => {
    state.clicks += 1;
    button.textContent = `Clicked ${state.clicks}`;
  });

  // The keys the field gets, and whether each came from the system (isTrusted).
  const field = document.getElementById('type-field');
  state.keys = { down: 0, untrusted: 0, focusEvents: [] };
  field.addEventListener('keydown', (e) => {
    state.keys.down += 1;
    if (!e.isTrusted) state.keys.untrusted += 1;
  });
  for (const type of ['focus', 'blur']) {
    field.addEventListener(type, () => state.keys.focusEvents.push({ type, t: now() }));
  }
  state.typed = () => ({
    value: field.value,
    hasFocus: document.hasFocus(),
    active: document.activeElement ? document.activeElement.id || document.activeElement.tagName : null,
    keys: state.keys,
  });

  // Put the drop area back for the next drag.
  state.reset = () => {
    dropLabel.textContent = 'Drop here';
    drop.classList.remove('over');
    state.dragLog = [];
    state.drops = [];
  };

  // Rectangles in CSS pixels of what the check crops and aims at.
  state.rects = () => {
    const out = {};
    for (const id of ['sharp', 'para', 'chart', 'gpu', 'tile', 'drop', 'hand-button', 'palette', 'type-field']) {
      const el = document.getElementById(id);
      if (!el) continue;
      const r = el.getBoundingClientRect();
      out[id] = { x: r.left, y: r.top, width: r.width, height: r.height };
    }
    return out;
  };

  state.windowInfo = () => ({
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    outerWidth: window.outerWidth,
    outerHeight: window.outerHeight,
    screenX: window.screenX,
    screenY: window.screenY,
    screenWidth: screen.width,
    screenHeight: screen.height,
    devicePixelRatio: window.devicePixelRatio,
    scrollbarWidth: window.innerWidth - document.documentElement.clientWidth,
    reducedMotion: matchMedia('(prefers-reduced-motion: reduce)').matches,
    userAgent: navigator.userAgent,
  });

  const fontSpecs = [
    '300 12px Rubik',
    '400 14px Rubik',
    '600 16px Rubik',
    '400 12.5px "Source Code Pro"',
    '600 12.5px "Source Code Pro"',
  ];

  async function loadFonts() {
    await Promise.all(fontSpecs.map((spec) => document.fonts.load(spec).catch(() => [])));
    await document.fonts.ready;
    for (const spec of fontSpecs) state.fonts[spec] = document.fonts.check(spec);
    state.fontFaces = [...document.fonts].map((f) => ({ family: f.family, weight: f.weight, status: f.status }));
  }

  function webglInfo() {
    try {
      const canvas = document.createElement('canvas');
      const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
      if (!gl) return { error: 'no WebGL context' };
      const ext = gl.getExtension('WEBGL_debug_renderer_info');
      return {
        version: gl.getParameter(gl.VERSION),
        vendor: gl.getParameter(gl.VENDOR),
        renderer: gl.getParameter(gl.RENDERER),
        unmaskedVendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null,
        unmaskedRenderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null,
      };
    } catch (err) {
      return { error: String(err) };
    }
  }

  const frame = () => new Promise((resolve) => requestAnimationFrame(() => resolve()));
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // Rings over a teal to gold ramp: fine detail, and colors the check can
  // find in a frame.
  const WGSL = `
struct VOut { @builtin(position) pos: vec4f, @location(0) uv: vec2f };
@vertex fn vs(@builtin(vertex_index) i: u32) -> VOut {
  var p = array<vec2f, 3>(vec2f(-1.0, -1.0), vec2f(3.0, -1.0), vec2f(-1.0, 3.0));
  var o: VOut;
  o.pos = vec4f(p[i], 0.0, 1.0);
  o.uv = p[i] * 0.5 + vec2f(0.5, 0.5);
  return o;
}
@fragment fn fs(v: VOut) -> @location(0) vec4f {
  let c = v.uv - vec2f(0.5, 0.5);
  let r = length(c);
  let rings = 0.5 + 0.5 * cos(r * 90.0);
  let base = mix(vec3f(0.05, 0.45, 0.55), vec3f(0.95, 0.75, 0.2), v.uv.x);
  return vec4f(base * (0.55 + 0.45 * rings), 1.0);
}`;

  async function drawWebGpu() {
    const gpu = state.gpu;
    const note = document.getElementById('gpu-note');
    if (!navigator.gpu) {
      gpu.error = 'navigator.gpu is missing';
      note.textContent = 'WebGPU: no navigator.gpu';
      return;
    }
    // A request before the page's first frames can resolve null while
    // Chrome's GPU process comes up, so ask after two frames, then again.
    await frame();
    await frame();
    let adapter = null;
    const started = performance.now();
    while (!adapter && performance.now() - started < 10000) {
      gpu.attempts += 1;
      try {
        adapter = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
      } catch (err) {
        gpu.error = String(err);
      }
      if (!adapter) {
        await frame();
        await sleep(250);
      }
    }
    if (!adapter) {
      gpu.error = gpu.error || 'requestAdapter resolved null';
      note.textContent = 'WebGPU: no adapter';
      return;
    }
    gpu.adapter = true;
    let info = adapter.info || null;
    if (!info && adapter.requestAdapterInfo) {
      try { info = await adapter.requestAdapterInfo(); } catch (err) { gpu.infoError = String(err); }
    }
    if (info) {
      gpu.info = {
        vendor: info.vendor, architecture: info.architecture,
        device: info.device, description: info.description,
      };
      if ('isFallbackAdapter' in info) gpu.fallback = info.isFallbackAdapter;
    }
    if (gpu.fallback === undefined && 'isFallbackAdapter' in adapter) gpu.fallback = adapter.isFallbackAdapter;
    gpu.features = [...adapter.features].sort();
    const device = await adapter.requestDevice();
    device.lost.then((lost) => { gpu.lost = lost.message || String(lost.reason); });
    const canvas = document.getElementById('gpu');
    canvas.width = Math.round(216 * devicePixelRatio);
    canvas.height = Math.round(216 * devicePixelRatio);
    const context = canvas.getContext('webgpu');
    const format = navigator.gpu.getPreferredCanvasFormat();
    context.configure({ device, format, alphaMode: 'opaque' });
    const module = device.createShaderModule({ code: WGSL });
    const pipeline = device.createRenderPipeline({
      layout: 'auto',
      vertex: { module, entryPoint: 'vs' },
      fragment: { module, entryPoint: 'fs', targets: [{ format }] },
      primitive: { topology: 'triangle-list' },
    });
    const encoder = device.createCommandEncoder();
    const pass = encoder.beginRenderPass({
      colorAttachments: [{
        view: context.getCurrentTexture().createView(),
        clearValue: { r: 0.06, g: 0.09, b: 0.16, a: 1 },
        loadOp: 'clear',
        storeOp: 'store',
      }],
    });
    pass.setPipeline(pipeline);
    pass.draw(3);
    pass.end();
    device.queue.submit([encoder.finish()]);
    await device.queue.onSubmittedWorkDone();
    gpu.drawn = true;
    gpu.format = format;
    gpu.canvas = [canvas.width, canvas.height];
    const said = gpu.info ? [gpu.info.vendor, gpu.info.architecture, gpu.info.description].filter(Boolean).join(' ') : 'adapter';
    note.textContent = `WebGPU: ${said || 'adapter'}${gpu.fallback ? ' (fallback)' : ''}`;
  }

  // A GPU process in trouble can leave a promise pending for good: each step
  // gets a bound, so ready always comes and says what did not.
  const within = (promise, ms, what) => Promise.race([
    promise,
    sleep(ms).then(() => { throw new Error(`${what} did not settle in ${ms / 1000} s`); }),
  ]);
  const failed = (name, err) => {
    const text = `${name}: ${String(err && err.stack ? err.stack : err)}`;
    state.error = state.error ? `${state.error}\n${text}` : text;
  };

  (async () => {
    try {
      await within(loadFonts(), 20000, 'the fonts');
    } catch (err) {
      failed('fonts', err);
    }
    state.webgl = webglInfo();
    try {
      await within(drawWebGpu(), 30000, 'WebGPU');
    } catch (err) {
      state.gpu.error = state.gpu.error || String(err);
      failed('webgpu', err);
    }
    await within(frame().then(frame), 2000, 'two frames').catch((err) => failed('frames', err));
    state.ready = true;
  })();
})();
