/**
 * What a `shade` pass asks autk-compute for (autk-grammar's `shade-gpu.ts`),
 * without the graphics card jsdom lacks: pictures of a city from the sun, the
 * card that adds their answers up, and rays toward the sun. Every answer here
 * is a ray cast through the same triangles, so what a pass gives is what the
 * scene has. A pass's own rule decides which rays are asked for and what is
 * made of the answers: that is autk-grammar's, in the build the app bundles.
 */

type Way = ArrayLike<number>;
type Mesh = { positions: Float32Array; ownerIndices?: Uint32Array };
type Matrix = { cols: number; values: Uint32Array | Float32Array };
type Sampling = { directions: readonly Way[] };

const dot = (u: Way, v: Way) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
const cross = (u: Way, v: Way) => [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
const threes = (values: Float32Array) => Array.from({ length: values.length / 3 }, (_, at) => values.subarray(3 * at, 3 * at + 3));

/** The owners of the triangles a ray from *place* along *way* crosses more than *least* metres away, each once, the nearest first. */
function crossed({ positions, ownerIndices }: Mesh, place: Way, way: Way, least: number): number[] {
  const found = new Map<number, number>();
  for (let at = 0; at < positions.length; at += 9) {
    const [a, b, c] = threes(positions.subarray(at, at + 9));
    const [u, v, from] = [b, c, place].map((corner) => [0, 1, 2].map((axis) => corner[axis] - a[axis]));
    const p = cross(way, v);
    const size = dot(u, p);
    if (Math.abs(size) < 1e-12) continue;
    const q = cross(from, u);
    const [s, t, along] = [dot(from, p) / size, dot(way, q) / size, dot(v, q) / size];
    if (s < 0 || t < 0 || s + t > 1 || along <= least) continue;
    const owner = ownerIndices?.[at / 9] ?? 0;
    found.set(owner, Math.min(found.get(owner) ?? Infinity, along));
  }
  return [...found].sort(([, one], [, other]) => one - other).map(([owner]) => owner);
}

/** The columns of a picture's answers before those of its directions, which a pass reads past. */
const BEFORE = 4;
/** A step of the sun no picture was taken for, since the sun is down, as the card reads it. */
const DOWN = 0xffffffff;

/**
 * `ComputeRender.prepare`: a city to take pictures of. Its answers hold, for
 * each receiver, a bit for each direction, set when the receiver faces away
 * from the sun there or something hides it.
 */
export function pictures({ mesh, receivers, normals }: { mesh: Mesh; receivers: Float32Array; normals: Float32Array }) {
  return {
    async runGpu(_card: unknown, { sampling: { directions }, biasMeters }: { sampling: Sampling; biasMeters: number }): Promise<Matrix> {
      const cols = BEFORE + Math.ceil(directions.length / 32);
      const values = new Uint32Array((receivers.length / 3) * cols);
      const faces = threes(normals);
      threes(receivers).forEach((place, row) => directions.forEach((way, i) => {
        if (dot(way, faces[row]) <= 0 || crossed(mesh, place, way, biasMeters).length > 0) values[row * cols + BEFORE + (i >> 5)] |= 1 << (i & 31);
      }));
      return { cols, values };
    },
    async dispose() { },
  };
}

/** `GpuWorkspace.run`: a card whose one program is the pass's own, which follows each group's steps through a receiver's answers. */
export function onTheCard<T>(work: (card: any) => Promise<T>): Promise<T> {
  return work({
    upload: async (values: Matrix['values']): Promise<Matrix> => ({ cols: 1, values }),
    zeros: async (rows: number, cols: number): Promise<Matrix> => ({ cols, values: new Uint32Array(rows * cols) }),
    read: async ({ values }: Matrix) => values,
    release() { },
    async scatter({ inputs: [answers, order, minutes, starts], outputs: [out], rows }: { inputs: Matrix[]; outputs: Matrix[]; rows: number }) {
      const told = new Float32Array(out.values.buffer);
      for (let row = 0; row < rows; row++) {
        for (let group = 0; group < starts.values.length - 1; group++) {
          let [total, longest, stretch] = [0, 0, 0];
          for (let step = starts.values[group]; step < starts.values[group + 1]; step++) {
            const direction = order.values[step];
            const dark = direction !== DOWN && ((answers.values[row * answers.cols + BEFORE + (direction >> 5)] >> (direction & 31)) & 1) === 1;
            stretch = dark ? stretch + minutes.values[step] : 0;
            total += dark ? minutes.values[step] : 0;
            longest = Math.max(longest, stretch);
          }
          told.set([total, longest], row * out.cols + group * 2);
        }
      }
    },
  });
}

/** `ComputeRaycast.prepare`: a city whose buildings answer rays, the nearest alone or each on the way. */
export function rays({ mesh }: { mesh: Mesh }) {
  return {
    async run({ origins, sampling: { directions }, minDistance, query }: {
      origins: Float32Array; sampling: Sampling; minDistance: number; query: { type: 'closest' | 'all'; maxHits?: number };
    }) {
      const most = query.type === 'closest' ? 1 : query.maxHits!;
      const hits = threes(origins).flatMap((origin) => directions.map((way) => crossed(mesh, origin, way, minDistance)));
      return {
        counts: Uint32Array.from(hits, (hit) => Math.min(hit.length, most)),
        truncated: Uint8Array.from(hits, (hit) => (query.type === 'all' && hit.length > most ? 1 : 0)),
        hit: (ray: number, rank: number) => ({ ownerIndex: hits[ray][rank] }),
      };
    },
    async dispose() { },
  };
}
