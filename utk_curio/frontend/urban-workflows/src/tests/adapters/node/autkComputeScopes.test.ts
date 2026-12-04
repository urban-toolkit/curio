/**
 * A compute pass the GPU refused used to return zeros under a green Done:
 * example 07's sunlight came out the same for every road. WebGPU reports that
 * refusal only on the device. autk-compute 5 reads it in error scopes around a
 * pass's GPU work and rejects the pass with it, and the check fails the pass
 * with the GPU's reason, named by the table the pass writes. Each pass here
 * runs as autk-compute's engine runs one: in the error scopes of its own build,
 * on a stand-in device that reports what a test sets (_support/autkComputeStandIns).
 */
jest.mock('@urban-toolkit/autk-core', () => require('../../_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });

import { checkedPasses } from '../../../adapters/node/autkComputeScopes';
import {
    autkComputeModule,
    computeDevice,
    computeRuns,
    gpuErrors,
    resetComputeStandIns,
} from '../../_support/autkComputeStandIns';

/** A GPGPU pass that writes "doubled". */
const PASS = { dataRef: 'towers', outputTableName: 'doubled' };

/** The check around a compute adapter that runs each pass on autk-compute's engine, as the grammar's does. */
function checked() {
    const engine = new autkComputeModule.AutkComputeEngine();
    return checkedPasses({ resolveCompute: (_context: unknown, pass: any) => engine.gpgpuPipeline(pass) });
}

beforeEach(() => {
    resetComputeStandIns();
});

describe('checkedPasses', () => {
    it('returns the pass when the GPU reported nothing', async () => {
        const out = { type: 'FeatureCollection', features: [{ id: 1 }] };
        computeRuns.gpgpu.mockImplementation(async () => out);
        await expect(checked().resolveCompute({}, PASS)).resolves.toBe(out);
        expect(computeDevice.pushErrorScope).toHaveBeenCalledTimes(3);
        expect(computeDevice.popErrorScope).toHaveBeenCalledTimes(3);
    });

    it('fails with the GPU\'s reason when it refused the pipeline', async () => {
        gpuErrors.next = {
            internal: 'CreateComputePipelines failed with VK_ERROR_UNKNOWN\n - While initializing [ComputePipeline]',
        };
        await expect(checked().resolveCompute({}, PASS)).rejects.toThrow(
            /^doubled: the GPU could not run this compute pass: CreateComputePipelines failed with VK_ERROR_UNKNOWN$/,
        );
    });

    it('names the driver\'s refusal, not the validation errors that follow it', async () => {
        gpuErrors.next = {
            internal: 'Error creating pipeline state Compute function exceeds available stack space',
            validation: '[Invalid ComputePipeline (unlabeled)] is invalid due to a previous error.',
        };
        await expect(checked().resolveCompute({}, PASS)).rejects.toThrow(
            /^doubled: the GPU could not run this compute pass: Error creating pipeline state Compute function exceeds available stack space$/,
        );
    });

    it('fails on a validation error alone', async () => {
        gpuErrors.next = { validation: 'Binding size is smaller than the minimum' };
        await expect(checked().resolveCompute({}, PASS)).rejects.toThrow(
            /^doubled: the GPU could not run this compute pass: Binding size is smaller than the minimum$/,
        );
    });

    it('rethrows the run\'s own error, named by its table, and every scope is still closed', async () => {
        computeRuns.gpgpu.mockImplementation(() => {
            throw new Error('resultField or outputColumns must be provided');
        });
        await expect(checked().resolveCompute({}, PASS)).rejects.toThrow(
            /^doubled: resultField or outputColumns must be provided$/,
        );
        expect(computeDevice.popErrorScope).toHaveBeenCalledTimes(3);
    });
});
