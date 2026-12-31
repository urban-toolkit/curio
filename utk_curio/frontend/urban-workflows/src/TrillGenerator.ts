/**
 * Serializes the canvas into a Trill dataflow document, and keeps its version
 * history while the canvas is bound to no dataflow's doc: a bound canvas's
 * versions are the server's (`providers/history/serverHistory.ts`).
 *
 * The output format's canonical spec is `docs/schemas/trill.v1.json`; the prose
 * reference is `docs/TRILL-SPEC.md`. Adding a field here means declaring it
 * there - `TestDeclaredKeyCoverage` in
 * `backend/tests/test_projects/test_trill_schema.py` fails on a field the
 * examples use and the schema does not document, because the schema is
 * deliberately open and would otherwise accept it in silence.
 *
 * `loadTrill` in `hook/useCode.ts` is the matching reader.
 */
import type { HandCategories } from "./utils/dataflowCategories";
import { canvasPositionOf } from "./utils/canvasPosition";
import { canvasTemplateConfigToSpec } from "./utils/canvasTemplateConfigSpec";
import { dataPoolToSpec } from "./utils/dataPoolSpec";
import { normalizeWidgets } from "./utils/widgets/widgetModel";
import { datasetWidgetBindings } from "./utils/widgets/datasetWidgets";
import { normalizeSelections } from "./utils/references/selectionTags";
import { normalizeScenarios, type Scenario, type ScenarioSet } from "./utils/scenarios/scenarioModel";
import { normalizeScenarioSets } from "./utils/scenarios/scenarioSets";
import { registeredCategory } from "./utils/graphPreviewCategories";
import { initialNodeTitle } from "./utils/nodeTitle";
import { serverHistory } from "./providers/history/serverHistory";

export class TrillGenerator {

    static provenanceJSON: any = {
        id: "",
        nodes: [],
        edges: []
    };

    static latestTrill: string = "";

    static list_of_trills: any = {}; // [workflowName_timestamp] -> trill_spec

    /** #662: the canvas's scenarios, so a version snapshot carries them. The
     * flow's `setScenarios` keeps this current; `reset` clears it. */
    static scenarios: Scenario[] = [];

    /** The canvas's scenario sets (`dataflow.scenarioSets`), kept beside `scenarios`. */
    static scenarioSets: ScenarioSet[] = [];

    static reset() {
        this.forgetVersions();
        this.scenarios = [];
        this.scenarioSets = [];
    }

    /** Drop the versions recorded here: the canvas bound to its dataflow's
     *  doc, whose history the server keeps. */
    static forgetVersions() {
        this.provenanceJSON = { id: "", nodes: [], edges: [] };
        this.latestTrill = "";
        this.list_of_trills = {};
    }

    /** The plain-box graph a version is drawn with, each node in its
     *  registered descriptor's category. */
    static _extractGraphPreview(trill: any): { nodes: any[]; edges: any[] } {
        const nodes = (trill.dataflow?.nodes || []).map((n: any) => ({
            id: n.id,
            type: n.type,
            category: registeredCategory(n.type),
            x: n.x ?? 0,
            y: n.y ?? 0,
            w: n.width ?? null,
            h: n.height ?? null,
        }));
        const edges = (trill.dataflow?.edges || []).map((e: any) => ({
            source: e.source,
            target: e.target,
        }));
        return { nodes, edges };
    }

    /** A version key that is not already taken.
     *
     * The base is `<name>_<timestamp>`, which is what saved specs contain and
     * what `provenanceGraphNode.id` documents. That is not unique: the timestamp
     * has millisecond resolution and a single gesture can record more than one
     * version inside one millisecond. When it collided, several versions
     * collapsed onto one `versions` key, the graph grew duplicate node ids and
     * self-loop edges, and React reported two children with the same key — with
     * the real consequence that the provenance graph could silently drop or
     * duplicate a version. Committed projects on disk already contain this.
     *
     * A suffix keeps the format a plain string and a usable `versions` key, so
     * older files (whose ids never carry one) keep loading untouched.
     */
    private static _uniqueVersionId(name: string, timestamp: number): string {
        const base = `${name}_${timestamp}`;
        if (this.list_of_trills[base] === undefined) return base;
        let n = 2;
        while (this.list_of_trills[`${base}_${n}`] !== undefined) n += 1;
        return `${base}_${n}`;
    }

    static intializeProvenance(trill_spec: any){
        if (serverHistory()) return;
        const versionId = this._uniqueVersionId(
            trill_spec.dataflow.name, trill_spec.dataflow.timestamp,
        );
        this.latestTrill = versionId;
        this.list_of_trills[versionId] = trill_spec;

        this.provenanceJSON.id = trill_spec.dataflow.provenance_id;
        this.provenanceJSON.nodes.push({
            id: versionId,
            label: trill_spec.dataflow.name+" ("+trill_spec.dataflow.timestamp+")",
            timestamp: trill_spec.dataflow.timestamp,
            preview: this._extractGraphPreview(trill_spec)
        });
    }

    static addNewVersionProvenance(nodes: any, edges: any, name: string, task: string, change: string){
        if (serverHistory()) return;

        console.log("nodes", [...nodes]);

        console.log("adding new provenance version for Trill");

        // A snapshot carries the scenarios only when there are some.
        let new_trill = this.generateTrill(
            nodes, edges, name, task, undefined, undefined, undefined, undefined,
            this.scenarios.length > 0 ? this.scenarios : undefined,
            undefined,
            this.scenarioSets,
        );
        
        console.log("new_trill", new_trill);

        const versionId = this._uniqueVersionId(
            new_trill.dataflow.name, new_trill.dataflow.timestamp,
        );

        this.provenanceJSON.nodes.push({
            id: versionId,
            label: new_trill.dataflow.name+" ("+new_trill.dataflow.timestamp+")",
            timestamp: new_trill.dataflow.timestamp,
            preview: this._extractGraphPreview(new_trill)
        });

        this.list_of_trills[versionId] = new_trill;

        // An edge from a version to itself carries no history and duplicates an
        // existing key, which is how a colliding id showed up as a React
        // duplicate-key warning in the provenance graph.
        if(this.latestTrill && this.latestTrill !== versionId){
            this.provenanceJSON.edges.push({
                id: this.latestTrill+"_to_"+versionId,
                source: this.latestTrill,
                target: versionId,
                label: change
            });
        }

        this.latestTrill = versionId;

    }

    /** The canvas is again as the change that made the versions since
     *  *version* found it, as an undone delete leaves it: the next version is
     *  made from *version*, and those since stay, as a branch of it. */
    static backTo(version: string){
        if (this.list_of_trills[version] !== undefined) this.latestTrill = version;
    }

    static switchProvenanceTrill(name: string, loadTrillFunction: any){

        try{

            if(this.list_of_trills[name] == undefined)
                throw new Error("Non existant trill: "+name);

            this.latestTrill = name;
            loadTrillFunction(this.list_of_trills[name], undefined, true);

        }catch(error){
            console.error("Error switching provenance:", error);
        }


    }

    static getSerializableDataflowProvenance(): any {
        return {
            id: TrillGenerator.provenanceJSON.id,
            latest: TrillGenerator.latestTrill,
            graph: TrillGenerator.provenanceJSON,
            versions: TrillGenerator.list_of_trills,
        };
    }

    static loadDataflowProvenance(data: any): void {
        if (!data) return;
        TrillGenerator.provenanceJSON = data.graph || { id: "", nodes: [], edges: [] };
        TrillGenerator.latestTrill = data.latest || "";
        TrillGenerator.list_of_trills = data.versions || {};
    }

    /**
     * *categories* are the hand-set ones (`dataflow.categories`). Pass them from
     * a save, where the canvas's value is the truth and `{}` clears them; leave
     * them out anywhere else, and the key is not written, so the server keeps
     * what is on disk.
     *
     * *scenarios* (`dataflow.scenarios`, #662) follow the same rule: a save
     * passes the canvas's list and `[]` clears them. Their members are kept
     * only when they are among *nodes*. *scenarioSets* go with them: each
     * scenario is written in a set with its context and outcomes, filled in
     * the way the backend fills them (`normalizeScenarioSets`), and the sets
     * are written only when there are scenarios.
     *
     * *autoRun* (`dataflow.autoRun`, #845) too: a save passes the toggle, on
     * or off.
     */
    static generateTrill(nodes: any, edges: any, name: string, task: string = "", packages: string[] = [], description: string = "", datasets: any[] = [], categories?: HandCategories, scenarios?: Scenario[], autoRun?: boolean, scenarioSets?: ScenarioSet[]){

        let trill: any = {
            dataflow: {
                nodes: [] as any,
                edges: [] as any,
                name: name,
                task,
                timestamp: Date.now(),
                provenance_id: name,
                packages,
            }
        };
        if (description) {
            trill.dataflow.description = description;
        }
        if (categories) {
            trill.dataflow.categories = categories;
        }
        if (typeof autoRun === "boolean") {
            trill.dataflow.autoRun = autoRun;
        }

        const datasetRefs = new Map<string, any>();
        for (const dataset of datasets || []) {
            const id = dataset?.datasetId || dataset?.id;
            if (id) datasetRefs.set(id, dataset);
        }

        for(const node of nodes){
            let trill_node: any = {};

            trill_node.id = node.data.nodeId;
            // Persist dispatcher id (`data.nodeType`); RF `type` stays a sentinel for all UniversalNode-backed templates.
            trill_node.type = node.data?.nodeType ?? node.type;

            // The canvas spot, so a save from the dashboard or the notebook view doesn't corrupt the layout
            const workflowPos = canvasPositionOf(node);
            trill_node.x = workflowPos.x;
            trill_node.y = workflowPos.y;

            if(typeof node.data.nodeWidth === "number")
                trill_node.width = node.data.nodeWidth;

            if(typeof node.data.nodeHeight === "number")
                trill_node.height = node.data.nodeHeight;

            // Folded to its chip (the header's Minimize); `width` and `height`
            // stay the size it opens back to.
            if(node.data.minimized === true)
                trill_node.minimized = true;

            // The chip's own size, once its handle has resized it (#1235).
            if(typeof node.data.minimizedWidth === "number")
                trill_node.minimizedWidth = node.data.minimizedWidth;

            if(typeof node.data.minimizedHeight === "number")
                trill_node.minimizedHeight = node.data.minimizedHeight;

            if(node.data.dashboardPinned)
                trill_node.dashboardPinned = true;

            if(typeof node.data.dashboardX === "number"){
                trill_node.dashboardX = node.data.dashboardX;
                trill_node.dashboardY = node.data.dashboardY;
            }

            if(typeof node.data.dashboardWidth === "number"){
                trill_node.dashboardWidth = node.data.dashboardWidth;
                trill_node.dashboardHeight = node.data.dashboardHeight;
            }

            if(typeof node.data.saveOutputDataset === "boolean")
                trill_node.saveOutputDataset = node.data.saveOutputDataset;

            if(node.data.code != undefined){
                trill_node.content = node.data.code;
            }

            if(node.data.out != undefined)
                trill_node.out = node.data.out;
            
            if(node.data.in != undefined)
                trill_node.in = node.data.in;

            if(node.data.goal != undefined)
                trill_node.goal = node.data.goal;

            if(node.data.keywords != undefined){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.keywords = node.data.keywords;
            }

            if(Array.isArray(node.data.datasetRefs) && node.data.datasetRefs.length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.datasetRefs = node.data.datasetRefs;
            }

            if(node.data.datasetSource != undefined && node.data.datasetSource.datasetId != undefined){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.datasetSource = node.data.datasetSource;
            }

            // What each dataset widget was set to by a drop, and the refs it
            // bound, so the next drop after a reload takes their place.
            const datasetWidgets = datasetWidgetBindings(node.data);
            if(Object.keys(datasetWidgets).length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.datasetWidgets = datasetWidgets;
            }

            // The model a Model Catalog drop set, beside datasetRefs, so the
            // saved dataflow says which model a node runs.
            if(Array.isArray(node.data.modelRefs) && node.data.modelRefs.length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.modelRefs = node.data.modelRefs;
            }

            // dev/89: per-node appearance persists at the canonical
            // metadata.appearance shape — without this, a recolored post-it
            // would lose its color on the next canvas save.
            if(node.data.appearance != undefined && node.data.appearance.backgroundColor != undefined){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.appearance = node.data.appearance;
            }

            // #276: Simple View's chosen image column persists at
            // metadata.simpleVis, so a node pinned to the overlays stays
            // pinned across a save.
            if(node.data.simpleVis != undefined && typeof node.data.simpleVis.imageColumn === "string" && node.data.simpleVis.imageColumn){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.simpleVis = { imageColumn: node.data.simpleVis.imageColumn };
            }

            // #412: the rest of what the node settings modal saved
            // (data.packageTemplateConfig) persists at
            // metadata.packageTemplateConfig, without the code copy and the
            // port row ids (utils/canvasTemplateConfigSpec).
            const packageTemplateConfig = canvasTemplateConfigToSpec(node.data.packageTemplateConfig);
            if(packageTemplateConfig != undefined){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.packageTemplateConfig = packageTemplateConfig;
            }

            // #581: a Data Pool's conflict modes (data.dataPool) persist at
            // metadata.dataPool, only those that are not Overwrite, so an
            // untouched pool serializes as it did before (utils/dataPoolSpec).
            const dataPool = dataPoolToSpec(node.data.dataPool);
            if(dataPool != undefined){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.dataPool = dataPool;
            }

            // #662: the node's widgets and their values persist at
            // metadata.widgets, only when it has any, so a node without
            // widgets serializes as it did before.
            const widgets = normalizeWidgets(node.data.widgets);
            if(widgets.length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.widgets = widgets;
            }

            // #662: a copy made by Duplicate selection names the nodes it
            // descends from at metadata.copiedFrom, only when it is one.
            if(Array.isArray(node.data.copiedFrom) && node.data.copiedFrom.length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.copiedFrom = [...node.data.copiedFrom];
            }

            // #662: the node's selection tags and the ids each holds persist
            // at metadata.selections, only when it has any, so every run reads
            // the selection the canvas showed.
            const selections = normalizeSelections(node.data.selections);
            if(selections.length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.selections = selections;
            }

            // The agents' selections, an entry by view, persist at
            // metadata.sharedSelections as the dataflow holds them, only when
            // there are any.
            const sharedSelections = node.data.sharedSelections;
            if(sharedSelections != undefined && typeof sharedSelections === "object"
                && !Array.isArray(sharedSelections) && Object.keys(sharedSelections).length > 0){
                if(trill_node.metadata == undefined)
                    trill_node.metadata = {};

                trill_node.metadata.sharedSelections = {...sharedSelections};
            }

            // The node's one name (utils/nodeTitle.ts): its title, else its
            // template's label, so a saved node always says what it is called.
            const title = initialNodeTitle(node.data.nodeType, node.data.title);
            if(title)
                trill_node.title = title;

            if(node.data.appliedDatasets != undefined){
                for(const dataset of Object.values(node.data.appliedDatasets)){
                    const id = (dataset as any)?.datasetId || (dataset as any)?.id;
                    if(id && !datasetRefs.has(id))
                        datasetRefs.set(id, dataset);
                }
            }

            trill.dataflow.nodes.push(trill_node);
        }

        if(datasetRefs.size > 0){
            trill.dataflow.datasets = Array.from(datasetRefs.values());
        }

        for(const edge of edges){
            let trill_edge: any = {};

            if(edge.type == "BIDIRECTIONAL_EDGE"){ // This is an interaction edge
                trill_edge.type = "Interaction";
            }

            trill_edge.id = edge.id;
            trill_edge.source = edge.source;
            trill_edge.target = edge.target;

            // Persist the concrete handles. Slot wiring (`in_N` on merge
            // nodes) must not depend on loadTrill's edge-id heuristic —
            // agent-built edges have plain UUID ids, so without these fields
            // their slot assignment is lost and they reload as unrenderable
            // `"in"` edges (dev/64). Omitted when absent to keep specs lean.
            if (edge.sourceHandle) trill_edge.sourceHandle = edge.sourceHandle;
            if (edge.targetHandle) trill_edge.targetHandle = edge.targetHandle;

            if(edge.data != undefined && edge.data.keywords != undefined){
                if(trill_edge.metadata == undefined)
                    trill_edge.metadata = {};

                trill_edge.metadata.keywords = edge.data.keywords;
            }

            trill.dataflow.edges.push(trill_edge);
        }

        if (scenarios) {
            const nodeIds: string[] = trill.dataflow.nodes.map((n: any) => n.id);
            const kept = normalizeScenarios(scenarios, nodeIds);
            if (kept.length > 0) {
                const sets = normalizeScenarioSets(kept, scenarioSets ?? [], nodeIds, trill.dataflow.edges, name);
                trill.dataflow.scenarios = sets.scenarios;
                trill.dataflow.scenarioSets = sets.sets;
            } else {
                trill.dataflow.scenarios = kept;
            }
        }

        return trill;
    
    }

}
