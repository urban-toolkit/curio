import { NodeTemplateId } from "./registry/types";
import { recordExecProvenance } from "./utils/executionResult";
import { executionInputRef } from "./utils/flowOutputRef";
import { runNodeOnBackend, runsAbove } from "./utils/nodeRunRequest";

/**
 * The step a browser ran, an Autark node's on its GPU, whose rows a run stores
 * (`NodeRun.result_of`, backend execution/node_exec.py): the node's type, its
 * document as it ran, its input as references, and its wired circles. With
 * `storedAs`, the output that holds the same rows already, none are sent.
 */
export type BrowserStep = { nodeType: string; code: string; input: unknown; inputSlots: number[]; storedAs?: string };

export class JavaScriptInterpreter {
    public interpretCode(
        unresolvedUserCode: string,
        userCode: string,
        input: string,
        inputTypes: string[],
        callback: any,
        nodeType: NodeTemplateId,
        nodeId: string,
        workflow_name: string,
        nodeExecProv: any,
        dataflowId?: string | null,
        saveOutputDataset = false,
        nodeName?: string,
        inputSlots?: number[],
        resultOf?: BrowserStep,
        /** Tell the server of this tab's runs that the input came from (`runsAbove`). */
        tellsRunsAbove = false,
        /** The document of an Autark loader that the page compiled to *userCode*,
         *  for the server to compile itself (`NodeRun.loads`). */
        loads?: string,
    ) {
        const callbackError = (message: string) => {
            callback({
                stdout: [],
                stderr: message,
                output: { path: "", dataType: "str" },
            });
        };

        const startedAt = new Date();

        runNodeOnBackend(
            "/processJavaScriptCode",
            {
                code: userCode,
                input: executionInputRef(input),
                inputTypes: inputTypes,
                nodeType: nodeType,
                nodeId: nodeId,
                ...(dataflowId ? { dataflowId } : {}),
                ...(nodeName ? { nodeName } : {}),
                // What the node holds, where its chips make the code another
                // text: agents know the run by it (`NodeRun.content`).
                ...(unresolvedUserCode !== userCode ? { content: unresolvedUserCode } : {}),
                // The wired circles: the value on circle k is the code's input_k.
                ...(inputSlots && inputSlots.length > 0 ? { inputSlots } : {}),
                ...(resultOf ? { resultOf } : {}),
                ...(tellsRunsAbove ? { ranHere: runsAbove(executionInputRef(input)) } : {}),
                ...(loads ? { loads } : {}),
                saveOutputDataset,
            },
            nodeId,
            (json) => {
                recordExecProvenance(nodeExecProv, {
                    startedAt,
                    finishedAt: new Date(),
                    workflowName: workflow_name,
                    nodeId,
                    input,
                    reply: json,
                    code: unresolvedUserCode,
                });

                callback(json);
            },
            callbackError,
        );
    }
}
