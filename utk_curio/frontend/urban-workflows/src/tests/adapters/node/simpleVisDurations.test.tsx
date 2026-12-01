/**
 * Simple View's table reads a duration column in words, as every node's table
 * does (utils/durationText): a trip time (dropoff minus pickup) reaches the
 * page as counts of its unit, which the envelope's schema names
 * `timedelta64[us]` (#1685). Each cell reads `25 min 30 s`, its tooltip the
 * count and its unit, and an int64 column of the same numbers stays numbers.
 * The rows the view hands on keep the counts.
 */
import React from 'react';
import { render, act } from '@testing-library/react';
import { useSimpleVisBehavior } from '../../../adapters/node/simpleVisBehavior';
import { fetchData } from '../../../services/api';

jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'sv-1' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ workflowNameRef: { current: 'wf' }, updateDataNode: jest.fn() }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock('../../../services/api', () => ({ fetchData: jest.fn() }));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

const nodeState = { setOutput: jest.fn() } as any;

function Harness({ data }: { data: any }) {
  const { contentComponent } = useSimpleVisBehavior(data, nodeState);
  return <>{contentComponent}</>;
}

/** The trip table as `/get` answers it. */
const TRIPS = {
  dataType: 'dataframe',
  data: {
    trip: [1, 2, 3],
    trip_time: [1530000000, 3660000000, null],
    counted: [1530000000, 3660000000, null],
  },
  schema: { trip: 'int64', trip_time: 'timedelta64[us]', counted: 'int64' },
};

/** Each body row's cells, as [text, tooltip]. */
const cellsOf = (container: HTMLElement) =>
  Array.from(container.querySelectorAll('tbody tr')).map((tr) =>
    Array.from(tr.querySelectorAll('td')).map((td) => [td.textContent, td.getAttribute('data-tooltip')]),
  );

const TRIP_CELLS = [
  [['1', null], ['25 min 30 s', '1530000000 microseconds'], ['1530000000', null]],
  [['2', null], ['1 h 1 min', '3660000000 microseconds'], ['3660000000', null]],
  [['3', null], ['null', null], ['null', null]],
];

describe("Simple View's table reads a duration column in words", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (fetchData as jest.Mock).mockResolvedValue(TRIPS);
  });

  it('read by its artifact, as a run hands it on: words, the count in each tooltip, and the counts handed on', async () => {
    const data = { nodeId: 'sv-1', input: { path: 'art-trips', dataType: 'dataframe' }, outputCallback: jest.fn() };
    const { container } = render(<Harness data={data} />);
    await act(async () => {});
    expect(fetchData).toHaveBeenCalledWith('art-trips');
    expect(cellsOf(container)).toEqual(TRIP_CELLS);
    // What the view holds as its output is the envelope, its counts untouched.
    const output = nodeState.setOutput.mock.calls[nodeState.setOutput.mock.calls.length - 1][0];
    expect(output.content.data.trip_time).toEqual([1530000000, 3660000000, null]);
  });

  it('held inline, as a dashboard tile is handed it: the same words', async () => {
    const { container } = render(<Harness data={{ nodeId: 'sv-1', input: TRIPS, outputCallback: jest.fn() }} />);
    await act(async () => {});
    expect(fetchData).not.toHaveBeenCalled();
    expect(cellsOf(container)).toEqual(TRIP_CELLS);
  });
});
