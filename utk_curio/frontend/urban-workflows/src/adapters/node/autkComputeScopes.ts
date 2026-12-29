/**
 * A compute pass the GPU refused must fail its block, not return zeros.
 *
 * WebGPU never throws for a shader or pipeline the GPU refuses: it reports it
 * as an error on the device, ``createComputePipeline`` hands back an invalid
 * pipeline, the dispatch does nothing, and the read-back buffer still holds
 * zeros, which autk-compute would write into every feature. Example 07's
 * sunlight column came out the same for every road that way, under a green
 * Done, on a driver that could not build its pipeline. autk-compute 5 runs the
 * GPU work of every GPGPU and render pass in validation, out-of-memory and
 * internal error scopes on its device, and rejects a pass a scope caught an
 * error in with a line for each such error (``GPU internal error: ...``).
 *
 * Every pass Curio runs, a map node's in the grammar's run (its grammar takes
 * ``checkedPasses`` as its ``wrapComputeAdapter``, autk-grammar 5.7.0) and a
 * compute step's, goes through ``checkedPasses``: a pass that fails, the GPU
 * refusing it or the grammar, is named by the table it writes, and the GPU's
 * refusal is told in one line of its own words (``gpuRefusal``).
 */

// The error to name first: an internal one is the driver's refusal; the
// validation ones that follow only say something was "invalid due to a
// previous error".
const PRECEDENCE = ['internal', 'out-of-memory', 'validation'] as const;

type Scope = (typeof PRECEDENCE)[number];

// Where autk-compute's rejection starts each scope's error: after the name of
// its step at the start ("ComputeGpgpu: ", "directional occlusion: "), which
// autk-grammar puts the pass before ('Shade pass "shade": directional
// occlusion: '), and on each line after.
const SCOPE_ERROR = /(?:^[^\n]*?: |\n)GPU (validation|out-of-memory|internal) error: /g;

function firstLine(text: string): string {
    return (text.split('\n').find((line) => line.trim()) ?? text).trim();
}

/**
 * What the GPU said when it refused a pass, read from the error autk-compute
 * rejects the pass with: the first line of its internal error, else of its
 * out-of-memory one, else of its validation one. Null for an error no scope
 * caught, which is told as it is.
 */
export function gpuRefusal(message: string): string | null {
    const marks = [...message.matchAll(SCOPE_ERROR)];
    const caught: Partial<Record<Scope, string>> = {};
    marks.forEach((mark, i) => {
        const end = i + 1 < marks.length ? marks[i + 1].index! : message.length;
        caught[mark[1] as Scope] ??= message.slice(mark.index! + mark[0].length, end);
    });
    const first = PRECEDENCE.map((scope) => caught[scope]).find((text) => text !== undefined);
    return first === undefined ? null : firstLine(first);
}

/**
 * autk-grammar's compute adapter, as ``createComputeAdapter`` makes it and an
 * ``AutkGrammar`` hands it to ``wrapComputeAdapter``, or its compute steps
 * (``createComputeSteps``): ``resolveCompute`` runs one pass of a document.
 */
export interface PassAdapter {
    resolveCompute(context: unknown, pass: any): Promise<unknown>;
}

/** The table *pass* writes: its `outputTableName`, else a GPGPU or clusters pass's `dataRef`. */
function tableWrittenBy(pass: any): string {
    const name = pass?.outputTableName ?? (pass?.type === 'render' ? undefined : pass?.dataRef);
    return typeof name === 'string' && name ? name : 'compute';
}

/**
 * *adapter* with every pass it runs checked: a pass that fails, the GPU
 * refusing it or the grammar, is named by the table it writes, and a refusal
 * of the GPU, which autk-compute reports for a GPGPU or render pass, is told
 * as "the GPU could not run this compute pass" with the GPU's reason
 * (``gpuRefusal``). A windows or clusters pass, which the grammar runs on the
 * CPU, fails as the grammar says. Each pass runs on the database it was given,
 * as autk-grammar's engine hands it on: the grammar's compute reads a
 * `fromFeature` table from the cache of its own data adapter, which the node's
 * handed GeoJSON fills, so no table is read for it here.
 */
export function checkedPasses(adapter: PassAdapter): PassAdapter {
    return {
        resolveCompute: async (context, pass) => {
            try {
                return await adapter.resolveCompute(context, pass);
            } catch (e) {
                const message = e instanceof Error ? e.message : String(e);
                const refused = gpuRefusal(message);
                const told = refused === null ? message : `the GPU could not run this compute pass: ${refused}`;
                throw new Error(`${tableWrittenBy(pass)}: ${told}`);
            }
        },
    };
}
