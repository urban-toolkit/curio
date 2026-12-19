import binding from './binding.json';
import manifest from '../../manifest.json';

export const studioType = manifest.id + '/model-studio';
export const studioBehavior = manifest.id + '/recife-studio';

const marker = '# west-loop-studio ';
const stateLine = /^# west-loop-studio (.*)$/m;
const windowLine = /^(\s*pilot_window=)(?:\[!! pilot_window !!\]|"[^"]*")(,\s*)$/m;
const scoreLine = /^(\s*minimum_score=)(?:\[!! minimum_score !!\]|\d+(?:\.\d+)?)(,\s*)$/m;

export const defaultScore = 0.5;
export const minimumScore = 0.05;

export function validScore(score: unknown): score is number {
  return typeof score === 'number' && Number.isFinite(score) && score >= minimumScore && score <= 1;
}

export function readSettings(code: string): Record<string, any> {
  const saved = code.match(stateLine)?.[1];
  const options = saved ? JSON.parse(saved) : {};
  return {...options, learning: {
    datasetVersion: binding.datasetVersion,
    sourceVersion: binding.datasetVersion,
    modelWorkspaceId: binding.workspace,
    ...options.learning,
  }};
}

export function writeSettings(code: string, settings: Record<string, unknown>) {
  const line = marker + JSON.stringify(settings);
  return stateLine.test(code) ? code.replace(stateLine, () => line) : code.trimEnd() + '\n\n' + line + '\n';
}

export function preparePredictionCode(code: string, tile: string, score: number) {
  if (!/^(W\d{2}|\d{1,6}_\d{1,6})$/.test(tile) || !validScore(score)) {
    throw Error('Choose a map tile and a valid GeoAI score.');
  }
  if (!windowLine.test(code) || !scoreLine.test(code)) {
    throw Error('The Studio computation changed. Its tile and score could not be updated.');
  }
  return code.replace(windowLine, (_, start, end) => start + JSON.stringify(tile) + end)
    .replace(scoreLine, (_, start, end) => start + score + end);
}
