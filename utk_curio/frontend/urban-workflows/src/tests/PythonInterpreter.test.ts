import { PythonInterpreter } from '../PythonInterpreter';
import { NodeType } from '../constants';
import { holdNextReply } from './_support/heldReply';

const flushPromises = () => new Promise<void>(resolve => setTimeout(resolve, 0));

process.env.BACKEND_URL = 'http://localhost:5002';

jest.mock('../utils/authApi', () => ({
    getToken: () => 'test-token',
}));

jest.mock('../utils/formatters', () => ({
    formatDate: () => '2024-01-01T00:00:00',
    mapTypes: (t: any) => t,
}));

global.fetch = jest.fn();

const mockNodeExecProv = jest.fn();

/**
 * Isolated node execution introduces failure modes the in-process path never
 * had: a node killed for exceeding its memory cap, or stopped at the
 * wall-clock deadline. Those arrive as an ordinary 200 with a populated
 * `stderr` and an empty `output.path` (see the response contract in
 * utk_curio/sandbox/isolation/runner.py).
 *
 * The risk being tested is a silent success: if the UI keys off the HTTP
 * status instead of the body, a killed node renders as a node that returned
 * nothing, and the user sees no error at all.
 */
describe('PythonInterpreter', () => {
    let interpreter: PythonInterpreter;

    const run = (callback: jest.Mock) =>
        interpreter.interpretCode(
            'return 1',
            'return 1',
            '',
            [],
            callback,
            NodeType.PYTHON_COMPUTATION,
            'node-1',
            'workflow-1',
            mockNodeExecProv,
        );

    beforeEach(() => {
        interpreter = new PythonInterpreter();
        jest.clearAllMocks();
    });

    test('calls /processPythonCode and attaches the bearer token', async () => {
        (global.fetch as jest.Mock).mockResolvedValueOnce({
            ok: true,
            json: async () => ({
                stdout: [],
                stderr: '',
                input: { dataType: '' },
                output: { path: 'abc123', dataType: 'int' },
            }),
        });

        const callback = jest.fn();
        run(callback);
        await flushPromises();

        expect(global.fetch).toHaveBeenCalledTimes(1);
        const [url, options] = (global.fetch as jest.Mock).mock.calls[0];
        expect(url).toContain('/processPythonCode');
        expect(options.headers.Authorization).toBe('Bearer test-token');
    });

    test('indents the user code so it lands inside the userCode function', async () => {
        (global.fetch as jest.Mock).mockResolvedValueOnce({
            ok: true,
            json: async () => ({
                stdout: [],
                stderr: '',
                input: { dataType: '' },
                output: { path: 'abc', dataType: 'int' },
            }),
        });

        interpreter.interpretCode(
            'return 1',
            'x = 1\nreturn x',
            '',
            [],
            jest.fn(),
            NodeType.PYTHON_COMPUTATION,
            'node-1',
            'workflow-1',
            mockNodeExecProv,
        );
        await flushPromises();

        const [, options] = (global.fetch as jest.Mock).mock.calls[0];
        const body = JSON.parse(options.body);
        // The sandbox wraps this as `def userCode(...):\n<code>`, so every
        // line has to arrive already indented.
        expect(body.code).toBe('    x = 1\n    return x\n');
    });

    test('tells what the node holds when its chips make the code another text, and nothing of it otherwise', async () => {
        const reply = { ok: true, json: async () => ({ stdout: [], stderr: '', output: { path: 'abc', dataType: 'int' } }) };
        const sent = async (holds: string, code: string) => {
            (global.fetch as jest.Mock).mockResolvedValueOnce(reply);
            interpreter.interpretCode(
                holds, code, '', [], jest.fn(), NodeType.PYTHON_COMPUTATION, 'node-1', 'workflow-1', mockNodeExecProv);
            await flushPromises();
            return JSON.parse((global.fetch as jest.Mock).mock.calls.pop()[1].body);
        };
        expect(await sent('return [!! hours !!]', 'return 24')).toMatchObject({ code: '    return 24\n', content: 'return [!! hours !!]' });
        expect(await sent('return 24', 'return 24')).not.toHaveProperty('content');
    });

    test('names the wired circles, so the sandbox binds each edge to its input_k', async () => {
        const reply = {
            ok: true,
            json: async () => ({ stdout: [], stderr: '', output: { path: 'abc', dataType: 'int' } }),
        };
        (global.fetch as jest.Mock).mockResolvedValueOnce(reply).mockResolvedValueOnce(reply);
        const send = interpreter.interpretCode.bind(interpreter) as (...args: unknown[]) => void;
        const args = ['return input_3', 'return input_3', '', [], jest.fn(), NodeType.PYTHON_COMPUTATION,
            'node-1', 'workflow-1', mockNodeExecProv, 'flow-1', false, 'Node'];

        send(...args, [0, 3]);
        send(...args);
        await flushPromises();

        const bodies = (global.fetch as jest.Mock).mock.calls.map(([, options]) => JSON.parse(options.body));
        expect(bodies[0].inputSlots).toEqual([0, 3]);
        expect('inputSlots' in bodies[1]).toBe(false);
    });

    describe('isolated-execution failures surface as node errors', () => {
        const cases: Array<[string, string]> = [
            [
                'killed at the wall-clock deadline',
                'This node was stopped after 300s. It is still counted as a failure '
                    + 'rather than a partial result.',
            ],
            [
                'killed for exceeding the memory cap',
                'This node was killed by the operating system. The usual cause is '
                    + 'exceeding the memory limit of 4096 MB.',
            ],
            [
                'confinement could not be applied',
                'The sandbox could not confine this execution, so it refused to run '
                    + 'the node rather than run it unprotected.',
            ],
            [
                'a result the sandbox refused',
                'The isolated execution returned a result the sandbox refused: '
                    + 'unsafe filename in child manifest',
            ],
        ];

        test.each(cases)('%s reaches the callback as stderr', async (_name, stderr) => {
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: true,
                json: async () => ({
                    stdout: [],
                    stderr,
                    input: { dataType: '' },
                    // The failure contract: an empty output path.
                    output: { path: '', dataType: 'str' },
                }),
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            expect(callback).toHaveBeenCalledTimes(1);
            const result = callback.mock.calls[0][0];
            expect(result.stderr).toBe(stderr);
            expect(result.output.path).toBe('');
        });

        test('a killed node is not mistaken for a successful empty result', async () => {
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: true,
                json: async () => ({
                    stdout: ['partial output before the kill'],
                    stderr: 'This node was stopped after 300s.',
                    input: { dataType: '' },
                    output: { path: '', dataType: 'str' },
                }),
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            const result = callback.mock.calls[0][0];
            expect(result.stderr).not.toBe('');
            // stdout produced before the kill must survive: it is the main
            // debugging tool for a node that never finished.
            expect(result.stdout).toEqual(['partial output before the kill']);
        });

        test('stdout is preserved on a successful run too', async () => {
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: true,
                json: async () => ({
                    stdout: ['one', 'two'],
                    stderr: '',
                    input: { dataType: '' },
                    output: { path: 'abc', dataType: 'int' },
                }),
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            expect(callback.mock.calls[0][0].stdout).toEqual(['one', 'two']);
        });
    });

    describe('transport-level failures', () => {
        test('a sandbox_timeout body is surfaced with its message', async () => {
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: false,
                status: 504,
                json: async () => ({
                    error: 'sandbox_timeout',
                    message: 'The sandbox did not respond within 600s on /exec.',
                }),
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            const result = callback.mock.calls[0][0];
            expect(result.stderr).toContain('did not respond within 600s');
            expect(result.output.path).toBe('');
        });

        test('a sandbox_unauthorized body is surfaced rather than swallowed', async () => {
            // The backend returns this when the two processes disagree about
            // CURIO_SANDBOX_TOKEN (see routes.py::_sandbox_call).
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: false,
                status: 502,
                json: async () => ({
                    error: 'sandbox_unauthorized',
                    stderr: 'The sandbox rejected the backend on /exec.',
                    message: 'The sandbox rejected the backend on /exec.',
                }),
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            expect(callback.mock.calls[0][0].stderr).toContain('rejected the backend');
        });

        test('a non-JSON response does not leave the node silent', async () => {
            (global.fetch as jest.Mock).mockResolvedValueOnce({
                ok: false,
                status: 500,
                json: async () => {
                    throw new Error('Unexpected token < in JSON');
                },
            });

            const callback = jest.fn();
            run(callback);
            await flushPromises();

            expect(callback).toHaveBeenCalledTimes(1);
            expect(callback.mock.calls[0][0].stderr).toContain('invalid JSON');
        });
    });

    describe("a Play that waits for its node's downloads on first use", () => {
        // A Play the browser runs, as a hosted guest's does, is answered once
        // the node has run, and a node's first run downloads what it reads
        // first: SAM 3's weights are 3.4 GB. While the Play waits, the page
        // asks how far those downloads have come, naming the Play by the id it
        // was posted with, and the node says it, as a run on the server shows
        // its step_progress.
        const MESSAGE = 'Downloading model.safetensors, a file of the weights of model.curio.sam3: 1.21 of 3.44 GB (35%)';

        /** A backend that holds the Play's answer until the test sends it, and
         *  answers each ask of its progress with the next of *said*: a message,
         *  or an HTTP status it answers with instead. */
        const backend = (said: Array<string | number>) => {
            let answer = (): void => {
                throw new Error('the node never sent its run');
            };
            (global.fetch as jest.Mock).mockImplementation((url: string, init?: RequestInit) => {
                if ((init?.method ?? 'GET') === 'POST') {
                    return new Promise((resolve) => {
                        answer = () => resolve({
                            ok: true, status: 200,
                            json: async () => ({ stdout: [], stderr: '', output: { path: 'art-1', dataType: 'int' } }),
                        });
                    });
                }
                const next = said.length ? said.shift() : '';
                if (typeof next === 'number') {
                    return Promise.resolve({ ok: next < 400, status: next, json: async () => ({}) });
                }
                return Promise.resolve({ ok: true, status: 200, json: async () => ({ message: next }) });
            });
            return { answer: () => answer() };
        };
        const calls = () => (global.fetch as jest.Mock).mock.calls as Array<[string, RequestInit | undefined]>;
        const asks = () => calls().filter(([, init]) => (init?.method ?? 'GET') !== 'POST');

        test("says how far they have come, then Running... again, and asks no more once it is answered", async () => {
            jest.useFakeTimers();
            try {
                const server = backend([MESSAGE, '']);
                const callback = jest.fn();
                const shown: string[] = [];
                // Cast: the Play's progress callback, whatever the types of the code under test name.
                const send = interpreter.interpretCode.bind(interpreter) as (...args: unknown[]) => void;
                send('return 1', 'return 1', '', [], callback, NodeType.PYTHON_COMPUTATION, 'node-1', 'workflow-1',
                    mockNodeExecProv, 'flow-1', false, 'Node', [], (message: string) => shown.push(message));

                await jest.advanceTimersByTimeAsync(1000);
                const id = JSON.parse(String(calls()[0][1]?.body)).progressId;
                // The page asked how far the Play's downloads had come, by its id, signed in.
                expect(asks().map(([url]) => url)).toEqual([
                    expect.stringContaining(`/processPythonCode/progress?play=${encodeURIComponent(String(id))}`),
                ]);
                expect((asks()[0][1]?.headers as Record<string, string>).Authorization).toBe('Bearer test-token');
                expect(shown).toEqual([MESSAGE]);

                // The downloads over, the node runs.
                await jest.advanceTimersByTimeAsync(1000);
                expect(shown).toEqual([MESSAGE, '']);

                server.answer();
                await jest.advanceTimersByTimeAsync(0);
                expect(callback).toHaveBeenCalledTimes(1);
                const asked = asks().length;
                await jest.advanceTimersByTimeAsync(5000);
                expect(asks()).toHaveLength(asked);
                expect(shown).toEqual([MESSAGE, '']);
            } finally {
                jest.useRealTimers();
                (global.fetch as jest.Mock).mockReset();
            }
        });

        test("asks again after an ask the backend could not answer, and no more of one with no such ask", async () => {
            jest.useFakeTimers();
            try {
                backend([503, MESSAGE, 404, '']);
                const shown: string[] = [];
                const send = interpreter.interpretCode.bind(interpreter) as (...args: unknown[]) => void;
                send('return 1', 'return 1', '', [], jest.fn(), NodeType.PYTHON_COMPUTATION, 'node-1', 'workflow-1',
                    mockNodeExecProv, 'flow-1', false, 'Node', [], (message: string) => shown.push(message));

                // A busy backend's answer changes nothing on the node.
                await jest.advanceTimersByTimeAsync(1000);
                expect(shown).toEqual([]);
                await jest.advanceTimersByTimeAsync(1000);
                expect(shown).toEqual([MESSAGE]);
                // A backend with no such ask, as one from before it, is asked no more.
                await jest.advanceTimersByTimeAsync(1000);
                await jest.advanceTimersByTimeAsync(5000);
                expect(asks()).toHaveLength(3);
                expect(shown).toEqual([MESSAGE]);
            } finally {
                jest.useRealTimers();
                (global.fetch as jest.Mock).mockReset();
            }
        });

        test("asks nothing when it is answered within a second", async () => {
            jest.useFakeTimers();
            try {
                const server = backend([MESSAGE]);
                const shown: string[] = [];
                const send = interpreter.interpretCode.bind(interpreter) as (...args: unknown[]) => void;
                send('return 1', 'return 1', '', [], jest.fn(), NodeType.PYTHON_COMPUTATION, 'node-1', 'workflow-1',
                    mockNodeExecProv, 'flow-1', false, 'Node', [], (message: string) => shown.push(message));

                await jest.advanceTimersByTimeAsync(500);
                server.answer();
                await jest.advanceTimersByTimeAsync(5000);

                expect(asks()).toEqual([]);
                expect(shown).toEqual([]);
            } finally {
                jest.useRealTimers();
                (global.fetch as jest.Mock).mockReset();
            }
        });
    });

    describe('a run that waited for its turn (#888)', () => {
        // The backend answers every run, however long the run first waited for
        // its turn or a free slot, and its own timeout decides (#863). So the
        // reply can come long after the request was sent, past the backend's
        // own 600 s, and the node must still get it.
        const HELD_MS = 900_000;

        test('a reply that comes after the backend\'s 600 s still reaches the node', async () => {
            jest.useFakeTimers();
            try {
                const reply = holdNextReply(global.fetch as jest.Mock, {
                    stdout: [],
                    stderr: '',
                    output: { path: 'after-the-wait', dataType: 'int' },
                });
                const callback = jest.fn();
                run(callback);

                await jest.advanceTimersByTimeAsync(HELD_MS);
                reply.release();
                await jest.advanceTimersByTimeAsync(0);

                expect(callback).toHaveBeenCalledTimes(1);
                expect(callback.mock.calls[0][0].stderr).toBe('');
                expect(callback.mock.calls[0][0].output.path).toBe('after-the-wait');
            } finally {
                jest.useRealTimers();
            }
        });
    });
});
