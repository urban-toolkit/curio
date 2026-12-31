import { useFlowContext } from "../providers/FlowProvider";
import { ICodeDataContent, INodeData } from "../types";
import { useEffect, useRef, useState } from "react";
import { formatDate, mapTypes } from "../utils/formatters";
import { useProvenanceContext } from "../providers/ProvenanceProvider";
import { gatheredRefs, outputOfTabs, rowsAlone, sandboxArtifactId } from "../utils/flowOutputRef";
import { lazyRows } from "../utils/rowSource";
import { copyForFlags, noFlags } from "../utils/poolFlagCopy";
import { bringsNothingNew } from "../utils/restoredInput";
import { inputsOf, readInputTabs, tabsInAll } from "../utils/inputTabs";
import { tabNumbers } from "../utils/poolNumbers";

/**
 * A tab's rows. One function for every render: the Data Pool's table, built
 * with it, then changes only when the pool's output, its tabs or its active
 * tab do (adapters/node/dataPoolBehavior), and its body shows the server's
 * preview until that table changes (adapters/node/components/DataPoolContent).
 * Made anew in each render, it made a new table in each render, and the
 * preview gave way to the pool's own table whenever the node drew again.
 */
function createTableData(parsedOutput: ICodeDataContent) {
  // Lazy on purpose. DataPoolContent renders the 100-row preview from
  // /get-preview whenever it has one and falls back to this only when it
  // does not, so flattening the whole artifact here built 200k row objects
  // to display 100 of them. `lazyRows` builds a row when one is read: the
  // table's `rows.slice(0, maxRows)` costs a page, not an artifact.
  // @ts-ignore - parsedOutput is `any`-shaped through this hook
  return lazyRows(parsedOutput);
}

const useTableData = ({ data }: { data: INodeData }) => {
  const [tabData, setTabData] = useState<any[]>([]);
  // The number of each tab of `tabData`, among those of tables with no rows too.
  const [numbers, setNumbers] = useState<number[]>([]);
  const [activeTab, setActiveTab] = useState<string>("0");

  const dataInputBypass = useRef(false);
  const lastInputRef = useRef<unknown>(undefined);
  const { workflowNameRef } = useFlowContext();
  const { nodeExecProv } = useProvenanceContext();

  useEffect(() => {
    const isRun = dataInputBypass.current && !bringsNothingNew(data.input, lastInputRef.current);
    lastInputRef.current = data.input;
    if (isRun) {
      let startTime = formatDate(new Date());

      //data array error - James
      /*let typesInput: string[] = [];


            if (data.input != "") typesInput = data.input.dataType;

            let typesOuput: string[] = [...typesInput];
            */
      let typesInput: string[] = [];
      if (data.input && data.input.dataType) {
        typesInput = Array.isArray(data.input.dataType)
          ? data.input.dataType
          : [data.input.dataType];
      }
      let typesOuput: string[] = [...typesInput];
      //end data array error - James
      nodeExecProv(
        startTime,
        startTime,
        workflowNameRef.current,
        data.nodeId,
        mapTypes(typesInput),
        mapTypes(typesOuput),
        ""
      );
    }

    dataInputBypass.current = true;
  }, [data.input]);

  // `selectionEcho`: this run re-emits the same rows because of a selection
  // (another pool's propagation), so linked charts highlight rather than redraw.
  const processDataAsync = async (options?: { selectionEcho?: boolean }) => {
    try {
      const wrappers = inputsOf(data.input);

      if (wrappers.length === 0) {
        setTabData([]);
        return { code: "success", content: "" };
      }

      // Each input's tabs (utils/inputTabs), those of its layers with no rows
      // apart: they keep their numbers, and show nothing.
      const reads = await readInputTabs(wrappers);
      const { tabs, noRows } = tabsInAll(data.input, reads);

      const tabd: any[] = tabs.map ((item) => {
        // The flags go on a copy: an inline input is the upstream node's own
        // object (utils/poolFlagCopy). A tab of a pool before this one comes
        // without the inputs that pool names: this one names its own.
        const parsedInput = copyForFlags(rowsAlone(item));
        if(parsedInput.dataType == "dataframe") {
          let columns = Object.keys(parsedInput.data);
          let dfIndices = Object.keys(parsedInput.data[columns[0]]);

          if (parsedInput.data.interacted == undefined) {
              parsedInput.data.interacted = noFlags(parsedInput.data);

              for (const dfIndex of dfIndices) {
                  // initializing the interacted attribute
                  parsedInput.data.interacted[dfIndex] = "0";
              }
          }

          if (data.propagation != undefined) {
              // handling possible propagation of interaction from another pool
              let propagatedIndices = Object.keys(data.propagation).map(
                  (index: string) => {
                      return parseInt(index);
                  }
              );

              let interactedKeys = Object.keys(
                  parsedInput.data.interacted
              );

              for (let i = 0; i < interactedKeys.length; i++) {
                  let key = interactedKeys[i];

                  if (propagatedIndices.includes(i)) {
                      parsedInput.data.interacted[key] = data.propagation[i];
                  }
              }
          }
        }
        else if(parsedInput.dataType == "geodataframe") {
            for (const feature of parsedInput.data.features) {
                // initializing the interacted attribute
                feature.properties.interacted = "0";
            }

            if (data.propagation != undefined) {
                // handling possible propagation of interaction from another pool
                let propagatedIndices = Object.keys(data.propagation).map(
                    (index: string) => {
                        return parseInt(index);
                    }
                );

                for (let i = 0; i < parsedInput.data.features.length; i++) {
                    if (propagatedIndices.includes(i))
                        parsedInput.data.features[i].properties.interacted = data.propagation[i];
                }
            }
        }

        // Stringify the modified data for output
        // parsedInput.data = JSON.stringify(parsedInput.data);
        return parsedInput; // JSON.stringify(parsedInput);

      });

      // Build the downstream output exactly as the original DataPoolBox did:
      // send the fetched data object directly (no path attached) so downstream
      // boxes like the Autark node use the in-memory data rather than re-fetching from
      // the server and losing the initialised 'interacted' field.
      let callbackOutput: any;
      let contentOutput: any;

      // Layers read from one artifact, one or several, name it (`filename`): a
      // code node is sent that artifact (utils/flowOutputRef
      // `executionInputRef`), the one a run on the server hands it through the
      // pool. One layer an Autark node's list holds is built here, without it.
      // Several inputs are named beside the tabs too, in circle order, each by
      // the output it is read from, whatever tabs it gave (`gathered`): a code
      // node is sent the list of them. Not when one names no stored output, nor
      // when what one holds names another output, as a Python node's raster an
      // Autark node hands on does: a run reads that one among the tabs alone.
      // The one input of a pool is named too when it may hold several tables
      // (`tabsOf`): a node that goes by the tabs is sent that one as theirs.
      // And the tables with no rows, each with its number (`noRows`,
      // utils/poolNumbers), by which the nodes below count the tabs.
      const sourceIds = wrappers.map((w) => sandboxArtifactId(w));
      const inherited = data.input && typeof data.input === "object" && data.input.dataType === "outputs"
        && typeof data.input.filename === "string" && data.input.filename ? data.input.filename : null;
      const source = inherited ?? (sourceIds.length === 1 && sourceIds[0] ? sourceIds[0] : null);
      const namesAnother = reads.some(({ tabs }, at) => tabs.some((tab) =>
        tab.namedBy || (sourceIds[at] && tab.path && tab.path !== sourceIds[at])));
      const gathered = namesAnother ? null : gatheredRefs(data.input);
      const tabsOf = outputOfTabs(data.input, reads[0]?.read?.dataType);
      const names = {
        ...(source ? { filename: source } : {}), ...(gathered ? { gathered } : {}), ...(tabsOf ? { tabsOf } : {}),
        ...(noRows.length > 0 && tabd.length > 0 ? { noRows } : {}),
      };
      if (tabd.length === 1) {
        callbackOutput = Object.keys(names).length > 0 ? { ...tabd[0], ...names } : tabd[0];
        contentOutput  = callbackOutput;    // object stored in output.content
      } else if (tabd.length > 1) {
        callbackOutput = { data: tabd, dataType: "outputs", ...names };
        contentOutput  = { data: tabd, dataType: "outputs", ...names };
      } else {
        // None has a row. Several go on all the same, every tab of theirs: a
        // pool below counts them as it does once one has rows.
        callbackOutput = gathered ? { data: noRows.map(({ tab }) => tab), dataType: "outputs", ...names } : null;
        contentOutput  = '';
      }

      if (callbackOutput !== null && data.outputCallback) {
        data.outputCallback(data.nodeId, callbackOutput,
          options?.selectionEcho ? { selectionEcho: true } : undefined);
      }

      setTabData(tabd);
      setNumbers(tabNumbers(tabd.length, noRows));

      return { code: "success", content: contentOutput };

    } catch (error) {
      setTabData([]);
      console.error("Error processing data asynchronously:", error);
      return { code: "error", content: error instanceof Error ? error.message : String(error) };
    }
  };

  return {
    createTableData,
    processDataAsync,
    setActiveTab,
    activeTab,
    tabData,
    numbers,
  };
};

export default useTableData;
