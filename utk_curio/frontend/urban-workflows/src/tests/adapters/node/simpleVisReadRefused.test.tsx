/**
 * A Simple View whose input's read the server refused in words says those
 * words in its toast, as "Error loading artifact: This output holds more than
 * 256 MiB of JSON, more than Curio reads." Any other failed read keeps the
 * toast's own words.
 */
import React from 'react';
import { act, render } from '@testing-library/react';
import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';

const mockShowToast = jest.fn();
jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'big', target: 'sv-1' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ workflowNameRef: { current: 'wf' }, updateDataNode: jest.fn() }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock('../../../services/api', () => ({ fetchData: jest.fn() }));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

const api = jest.requireMock('../../../services/api') as { fetchData: jest.Mock };

function Harness({ data, nodeState }: { data: any; nodeState: any }) {
  const { contentComponent } = useSimpleVisBehavior(data, nodeState);
  return <>{contentComponent}</>;
}

/** An input that names its artifact, as a run's output reaches the view. */
const NAMED = { path: 'big-1', dataType: 'list' };

/** The toasts the view shows when the read of its input fails with *error*. */
async function toastsFor(error: Error) {
  api.fetchData.mockRejectedValueOnce(error);
  const data = { nodeId: 'sv-1', outputCallback: jest.fn(), interactionsCallback: jest.fn(), input: NAMED };
  render(<Harness data={data} nodeState={{ setOutput: jest.fn() }} />);
  await act(async () => {});
  return mockShowToast.mock.calls;
}

beforeEach(() => {
  mockShowToast.mockReset();
  api.fetchData.mockReset();
});

test('a read the server refused in words is said in those words', async () => {
  const words = 'Error loading artifact: This output holds more than 256 MiB of JSON, more than Curio reads.';

  expect(await toastsFor(new Error(words))).toEqual([[words, 'error']]);
});

test("any other failed read keeps the toast's own words", async () => {
  const failed = new Error('Failed to fetch file http://backend.test/get?fileName=big-1: Bad Gateway');

  expect(await toastsFor(failed)).toEqual([['Error fetching data. Please try again.', 'error']]);
});
