// jest-dom adds custom jest matchers for asserting on DOM nodes.
// allows you to do things like:
// expect(element).toHaveTextContent(/react/i)
// learn more: https://github.com/testing-library/jest-dom
import '@testing-library/jest-dom';
import { resetRunDetailsForTests } from './components/agents/attach/chat/runDetails';

// autk-map, which a map node's run asks for the page's WebGPU device
// (adapters/node/autkMapDevice): nothing to wait for, unless a suite stands
// it in itself. Mocked virtually, as every suite mocks it, so the run reads
// the one its suite stands in whatever suites ran before (tests/mockKinds.test.ts).
jest.mock('@urban-toolkit/autk-map', () => ({}), { virtual: true });

// Show run details is a viewer's own switch, kept in the browser: each case
// starts with it off, whatever an earlier case of its file turned on.
beforeEach(() => {
  try {
    window.localStorage.clear();
  } catch {
    // A test environment with no storage keeps nothing to clear.
  }
  resetRunDetailsForTests();
}); 