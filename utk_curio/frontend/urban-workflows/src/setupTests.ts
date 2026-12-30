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

// autk-core, whose geometry a map node's run asks which way it goes
// (adapters/node/autkDrawnDirectly): its own build, as a script Jest can read.
jest.mock('@urban-toolkit/autk-core', () => require('./tests/_support/autkComputeStandIns').autkCoreBuild(), { virtual: true });

// Monaco with its workers, which Jest cannot run. The rest of the editor's
// file loads as on the page, on demand, with the `@monaco-editor/react` a
// suite stands in (components/editing/monacoEditor).
jest.mock('./components/editing/monacoSetup', () => ({}));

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