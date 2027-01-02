// The stored outputs the server handed over, in the place of the page's reads
// of them: webpack.autk-data.config.js puts this module where the page's own
// code imports services/api, so that code reads its inputs in Node as it does
// on the page (utils/grammarInput, utils/inputTabs), and asks no server.

let held: Record<string, unknown> = {};

/** Hold *outputs*, what the sandbox answers for each output, by its artifact. */
export function holdOutputs(outputs: Record<string, unknown>): void {
    held = outputs;
}

/** What the sandbox answers for *artifact* (services/api `fetchData`). One that was not handed over fails, as a read does. */
export async function fetchData(artifact: string): Promise<any> {
    if (!Object.prototype.hasOwnProperty.call(held, artifact)) throw new Error(`The output ${artifact} was not handed over.`);
    return held[artifact];
}

export const fetchPreviewData = fetchData;
