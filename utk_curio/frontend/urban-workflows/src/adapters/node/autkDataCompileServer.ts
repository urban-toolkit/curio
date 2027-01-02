// The page's own code that the server runs in Node, bundled by
// webpack.autk-data.config.js into dist/autk-data-compile.cjs, which
// utk_curio/common/autk_data_compiler.py runs: the Autark data compiler
// (autkDataCompile.ts) a run on the server uses, called with `data` and how many
// circles the node has wired when they are several; called with `names`, what a
// dataflow's texts call tables by once an agent or a program changed its
// connections (utils/references/followedNames.ts); and, called with `tables`,
// what a map can call the tables of the stored outputs that feed it
// (utils/tablesFed.ts), which the page's reads find here (storedOutputsServer).
//
// The compiler reads an Autark document on stdin, its references already
// resolved, and writes the autk-db JavaScript the node's run in the browser
// posts to the sandbox: the data section's relative file URLs resolved against
// the sandbox token, then compiled with the document's `workspaces`, the two
// steps autkGrammarBehavior takes. It compiles the sources the node loads where
// it loads its data section (loadedSources): a document a run on the server runs
// has no compute pass, so its sources after compute load after the others. A
// document that writes a key autk-grammar 5 renamed, or one a node does not run yet, is
// refused as the node refuses it (contracts/autkGrammar): those words are all
// it writes, on stderr, and it exits with 1, so autk_data_compiler.py fails
// the run with them.

import { readFileSync } from 'fs';
import { autkKeyProblem } from '../../contracts/autkGrammar';
import { followNames } from '../../utils/references/followedNames';
import { tablesFed } from '../../utils/tablesFed';
import {
    SANDBOX_BACKEND_URL_TOKEN,
    compileDataSpecToAutkDbJs,
    loadedSources,
    resolveDataSourceUrls,
} from './autkDataCompile';
import { holdOutputs } from './storedOutputsServer';

const asked = JSON.parse(readFileSync(0, 'utf8'));
if (process.argv[2] === 'names') {
    const { before, after, tables } = asked;
    process.stdout.write(JSON.stringify(Object.fromEntries(followNames(before, after, ({ id }) => tables[id] ?? null))));
} else if (process.argv[2] === 'tables') {
    const { feeds, outputs } = asked;
    holdOutputs(outputs);
    // A read or a rule that fails ends Node with its words, as an error thrown above does.
    tablesFed(feeds).then((found) => process.stdout.write(JSON.stringify(found)));
} else {
    const keyProblem = autkKeyProblem(asked);
    if (keyProblem) {
        process.stderr.write(`${keyProblem}\n`);
        process.exit(1);
    }
    const sources: any[] = loadedSources(asked);
    const resolved = resolveDataSourceUrls({ data: sources }, SANDBOX_BACKEND_URL_TOKEN).data;
    const circles = process.argv[2] === 'data' ? Number(process.argv[3]) : 1;
    process.stdout.write(compileDataSpecToAutkDbJs(resolved, { workspaces: asked?.workspaces, circles }));
}
