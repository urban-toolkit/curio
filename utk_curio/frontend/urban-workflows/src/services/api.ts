import { getToken } from "../utils/authApi";
import { backendUrl } from "../utils/backendUrl";
import { pageDashboard, requestHeaders } from "../utils/requestHeaders";
import { isEnvelope } from "../utils/sandboxEnvelope";
import { embeddedArtifact, EmbeddedEnvelope, embeddedRaster, EmbeddedRaster } from "../standalone/dashboardPayload";
import { dashboardReadUrl, dashboardRunHeaders, dashboardRunProject, dashboardRunRead } from "./runs/dashboardRunFiles";
import { noteDashboardOutput } from "./runs/dashboardMedia";
import { askedOfPage, keepPageResult } from "./runs/dashboardRunSteps";
import { dataflowRead, openDataflowId } from "./dataflowReads";
import { refusedReadWords } from "./refusedReads";

export const ARROW_IPC_MIME = "application/vnd.apache.arrow.stream";

/**
 * Fetch an artifact as Arrow, falling back to JSON.
 *
 * The sandbox serves the same artifact either way. Arrow skips the pandas
 * materialisation and the JSON encode, which on the 100-user stress tier was
 * the difference between 467.7s and 100.9s server-side, and it sends roughly
 * half the bytes. It cannot serve every kind -- a dict, a list or a raster
 * comes back 415 -- so JSON stays the path for those and for any response
 * that is not a clean Arrow 200.
 */
async function fetchArtifactAsArrow(
    url: string,
    token: string | null | undefined,
    extraHeaders: Record<string, string> = {},
) {
    const response = await fetch(url, {
        headers: requestHeaders(token, {
            ...extraHeaders,
            Accept: ARROW_IPC_MIME,
            // Geometry arrives as WKB on this path, so the sandbox refuses a
            // geodataframe unless the client says it can decode it (utils/wkb).
            "X-Curio-Accept-Geometry": "wkb",
        }),
    });
    if (!response.ok) {
        // 415 is the sandbox saying "not a tabular kind" (or geometry without
        // the opt-in), which is an ordinary answer, not a failure.
        return null;
    }
    const contentType = response.headers.get("Content-Type") || "";
    if (!contentType.includes(ARROW_IPC_MIME)) {
        return null;
    }
    // Imported here, not at module scope: apache-arrow lives in a lazy chunk
    // (autk-db pulls it the same way), and a static import would put it in the
    // main bundle and slow first paint for everyone, including the people who
    // never open a data pool.
    const [{ tableFromIPC }, { tableToEnvelope }] = await Promise.all([
        import("apache-arrow"),
        import("./arrowEnvelope"),
    ]);
    const buffer = await response.arrayBuffer();
    const headers: Record<string, string> = {};
    response.headers.forEach((value, key) => {
        headers[key] = value;
    });
    const table = tableFromIPC(new Uint8Array(buffer));
    // tableFromIPC does NOT throw on a truncated or corrupt stream: it returns
    // a table with no columns. Without this check a half-delivered response
    // would render as an artifact with no data and no error, which is the
    // worst of the available outcomes. A genuinely empty frame still has its
    // columns, so this only catches the broken case.
    if (table.schema.names.length === 0) {
        throw new Error("Arrow response decoded to an empty table");
    }
    // The sandbox streams the table a batch at a time (#408), so a response
    // cut short part-way decodes to fewer rows, again without an error. It
    // says how many rows it sent; a different count is a broken response,
    // not a smaller artifact.
    const announced = response.headers.get("X-Curio-Rows");
    if (announced !== null && table.numRows !== Number(announced)) {
        throw new Error(`Arrow response ended after ${table.numRows} of ${announced} rows`);
    }
    return tableToEnvelope(table, headers);
}

/** What the preview endpoint sends back for a frame it had to cut down. */
const PREVIEW_ROWS = 100;

/** The first `PREVIEW_ROWS` of an embedded artifact, shaped like the preview
 * endpoint's answer (`firstRowsOf`). */
function previewOfEmbedded(fileName: string, envelope: EmbeddedEnvelope): any {
    return { ...firstRowsOf(envelope), filename: fileName };
}

/**
 * *envelope* with each table in it cut as the sandbox cuts it for a preview:
 * the table it is, or those a dict, a list or a tuple holds, at any depth.
 *
 * A dataframe comes back as its columns cut to length and a geodataframe as its
 * first features, and its own envelope says how many rows it has. Anything that
 * is no table the sandbox sends whole, with no preview keys at all, and so does
 * this: a number, a raster, a node's plain JSON.
 */
function firstRowsOf(envelope: EmbeddedEnvelope): EmbeddedEnvelope {
    const data: any = envelope.data;
    const cut = (total: number, rows: unknown): EmbeddedEnvelope =>
        ({ ...envelope, data: rows, preview: true, previewRows: PREVIEW_ROWS, totalRows: total });
    const within = (value: unknown) => (isEnvelope(value) ? firstRowsOf(value as EmbeddedEnvelope) : value);

    if (envelope.dataType === "geodataframe" && data && Array.isArray(data.features)) {
        const total = data.features.length;
        return total <= PREVIEW_ROWS ? envelope : cut(total, { ...data, features: data.features.slice(0, PREVIEW_ROWS) });
    }

    if (envelope.dataType === "dataframe" && data && typeof data === "object") {
        const columns = Object.keys(data);
        const first = columns.length ? data[columns[0]] : null;
        if (!Array.isArray(first) || first.length <= PREVIEW_ROWS) return envelope;
        return cut(first.length, Object.fromEntries(columns.map((name) => [
            name, Array.isArray(data[name]) ? data[name].slice(0, PREVIEW_ROWS) : data[name],
        ])));
    }

    if ((envelope.dataType === "list" || envelope.dataType === "outputs") && Array.isArray(data)) {
        return { ...envelope, data: data.map(within) };
    }

    // A dict of tables has each of its values in an envelope; any other is the
    // JSON it is.
    if (envelope.dataType === "dict" && data && typeof data === "object" && Object.values(data).every(isEnvelope)) {
        return { ...envelope, data: Object.fromEntries(Object.entries(data).map(([key, value]) => [key, within(value)])) };
    }

    return envelope;
}

export async function fetchData(fileName: string) {
    // A standalone dashboard was served with its rows inside it. Checked before
    // the request rather than after a failure, because the whole point is that
    // the page never reaches the network. The files its rows name are read
    // through the dashboard's links (runs/dashboardMedia), as are those of an
    // output a viewer's run made.
    const embedded = embeddedArtifact(fileName);
    if (embedded) {
        noteDashboardOutput(fileName, embedded);
        return { ...embedded, filename: fileName };
    }
    try {
        // An artifact a dashboard viewer's run made is read on its dashboard's
        // route; on a canvas, the open dataflow's route reads a saved output
        // where its Data Catalog keeps it (services/dataflowReads.ts).
        const dashboard = dashboardRunRead(fileName, "get", new URLSearchParams({ fileName }));
        const url = dashboard?.url
            ?? dataflowRead("get", new URLSearchParams({ fileName }))
            ?? `${backendUrl()}/get?fileName=${encodeURIComponent(fileName)}`;
        const extraHeaders = dashboard?.headers ?? {};
        console.log(`Fetching ${url}`);
        const _token = getToken();

        try {
            const viaArrow = await fetchArtifactAsArrow(url, _token, extraHeaders);
            if (viaArrow) {
                if (dashboard) noteDashboardOutput(fileName, viaArrow);
                return viaArrow;
            }
        } catch (arrowError: unknown) {
            // A decode fault must not cost the user their data: fall through
            // to the format that has always worked, and say so once.
            console.warn(
                "Arrow artifact fetch failed, falling back to JSON:",
                arrowError instanceof Error ? arrowError.message : String(arrowError),
            );
        }

        const response = await fetch(url, {
            headers: requestHeaders(_token, {
                ...extraHeaders,
                'Content-Type': 'application/json',
            }),
        });

        if (!response.ok) {
            // A read refused in its user's words fails in them; any other
            // keeps this message (services/refusedReads).
            const refused = await refusedReadWords(response);
            throw new Error(refused ?? `Failed to fetch file ${url}: ${response.statusText}`);
        }

        const jsonData = await response.json();

        console.log(`Fetched data`, jsonData);
        if (dashboard) noteDashboardOutput(fileName, jsonData);

        return jsonData;
    } catch (error: unknown) {
        console.error("Error:", error instanceof Error ? error.message : String(error));
        throw error;
    }
}

/** Rows a node made in the browser, as it hands them on. */
export interface NodeRows {
    dataType: "dataframe" | "geodataframe";
    data: unknown;
}

/**
 * Keep the rows *nodeId* made in the browser as an output, and answer the
 * reference to hand on in their place, `{path, dataType}`, as a run's output
 * is: a Python or JavaScript node reads only a stored output, and a save
 * records only those. A dashboard viewer's run that asked this page for the
 * node keeps them for this page instead (`keepPageResult`).
 */
export async function storeOutput(nodeId: string, value: NodeRows): Promise<{ path: string; dataType: string }> {
    if (askedOfPage(nodeId)) return keepPageResult(nodeId, value);
    const response = await fetch(`${backendUrl()}/storeOutput`, {
        method: "POST",
        headers: requestHeaders(getToken(), { "Content-Type": "application/json" }),
        body: JSON.stringify({ value }),
    });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok || typeof answer?.output?.path !== "string" || !answer.output.path) {
        throw new Error(answer?.error || `Could not keep the output (HTTP ${response.status})`);
    }
    return answer.output;
}

/**
 * Fetches a preview version of the data (first 100 rows) for display purposes.
 * This is more efficient than fetching the entire dataset when only displaying data.
 * 
 * @param fileName - The name of the file to fetch
 * @returns The preview data with metadata about row counts
 */
export async function fetchPreviewData(fileName: string) {
    // The Data Pool tile reads its preview through here rather than through
    // `fetchData`, so a standalone page has to answer here too or a pool tile
    // is the one thing on it that still calls out.
    const embedded = embeddedArtifact(fileName);
    if (embedded) {
        noteDashboardOutput(fileName, embedded);
        return previewOfEmbedded(fileName, embedded);
    }
    try {
        // Use the correct backend URL
        const base = backendUrl() || 'http://localhost:5002';
        const dashboard = dashboardRunRead(fileName, "get-preview", new URLSearchParams({ fileName }));
        const url = dashboard?.url
            ?? dataflowRead("get-preview", new URLSearchParams({ fileName }))
            ?? `${base}/get-preview?fileName=${encodeURIComponent(fileName)}`;
        console.log(`[fetchPreviewData] Fetching preview from ${url}`);
        const _token = getToken();
        const response = await fetch(url, {
            headers: requestHeaders(_token, {
                ...(dashboard?.headers ?? {}),
                'Content-Type': 'application/json',
            }),
        });

        if (!response.ok) {
            const refused = await refusedReadWords(response);
            throw new Error(refused ?? `Failed to fetch preview ${url}: ${response.statusText}`);
        }

        const jsonData = await response.json();
        console.log(`[fetchPreviewData] Fetched preview data:`, jsonData);
        if (dashboard) noteDashboardOutput(fileName, jsonData);

        return jsonData;
    } catch (error: unknown) {
        console.error("[fetchPreviewData] Error:", error instanceof Error ? error.message : String(error));
        throw error;
    }
}

/** The header the raster route describes the raster in, as JSON. */
export const RASTER_META_HEADER = "X-Curio-Raster";

export type FetchedRaster =
    | { ok: true; bytes: ArrayBuffer; meta: any }
    | {
        ok: false;
        status: number;
        meta?: any;
        /** What the server calls the reason, when it names one. */
        code?: string;
        message: string;
    };

/** The raster as the network would have answered, from what the page carries. */
function rasterFromPage(raster: EmbeddedRaster): FetchedRaster {
    if (raster.status !== 200) {
        return { ok: false, status: raster.status, meta: raster.meta, message: raster.message ?? `HTTP ${raster.status}` };
    }
    if (!raster.meta || typeof raster.geotiff !== "string") {
        return { ok: false, status: raster.status, message: "the raster came without its description" };
    }
    // Fresh bytes for every map: a load can take the buffer it is handed.
    const binary = atob(raster.geotiff);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return { ok: true, bytes: bytes.buffer, meta: raster.meta };
}

/**
 * A raster artifact's GeoTIFF bytes, for an Autark node to load, and what the
 * sandbox read of it (size, CRS, transform) in the `X-Curio-Raster` header.
 * `part` picks one raster out of a Python tuple, or out of a dict by its place
 * among the dict's values as `keyedFramesAsOutputs` reads them. A raster
 * larger than `maxCells` cells or `maxSide` on a side is not sent at all: the
 * answer is a 413 with its size, so nothing that large is downloaded only to
 * be refused.
 * A standalone dashboard carries the answer, given when the page was built, but
 * for a raster an Autark node handed on, which its page asks the dashboard for,
 * saying which output named it (`namedBy`). One the dashboard does not find is
 * asked for as anywhere else by a page someone is signed in on, and when it is
 * not found there either, the dashboard's answer is the answer: it says why.
 */
export async function fetchRaster(
    fileName: string,
    opts: { part?: number; maxCells: number; maxSide: number; namedBy?: string },
): Promise<FetchedRaster> {
    // Asked before any request, as `fetchData` asks for an embedded artifact.
    const embedded = embeddedRaster(fileName, opts.part);
    if (embedded) {
        return rasterFromPage(embedded);
    }
    const params = new URLSearchParams({
        fileName,
        maxCells: String(opts.maxCells),
        maxSide: String(opts.maxSide),
    });
    if (opts.part != null) params.set("part", String(opts.part));
    const token = getToken();
    const run = dashboardRunRead(fileName, "raster", params);
    const dashboard = pageDashboard();
    let notThere: FetchedRaster | null = null;
    if (!run && dashboard && opts.namedBy) {
        const query = new URLSearchParams(params);
        query.set("namedBy", opts.namedBy);
        const answer = await rasterAt(
            dashboardReadUrl(dashboard, "raster", query),
            requestHeaders(token, dashboardRunHeaders(opts.namedBy)),
        );
        if (answer.ok || answer.status !== 404 || !token) return answer;
        notThere = answer;
    }
    const url = run?.url ?? dataflowRead("raster", params) ?? `${backendUrl()}/raster?${params.toString()}`;
    const answer = await rasterAt(url, requestHeaders(token, run?.headers));
    return notThere && !answer.ok && answer.status === 404 ? notThere : answer;
}

/** What a raster route answers at *url*: the GeoTIFF with its description, or why there is none. */
async function rasterAt(url: string, headers: Record<string, string>): Promise<FetchedRaster> {
    const response = await fetch(url, { headers });
    if (!response.ok) {
        let body: any = null;
        try {
            body = await response.json();
        } catch {
            body = null;
        }
        return {
            ok: false,
            status: response.status,
            meta: body?.meta,
            code: typeof body?.error === "string" ? body.error : undefined,
            message: typeof body?.message === "string" ? body.message : `HTTP ${response.status}`,
        };
    }
    const header = response.headers.get(RASTER_META_HEADER);
    let meta: any = null;
    try {
        meta = header ? JSON.parse(header) : null;
    } catch {
        meta = null;
    }
    if (!meta) {
        return { ok: false, status: response.status, message: "the raster came without its description" };
    }
    return { ok: true, bytes: await response.arrayBuffer(), meta };
}

/** What a page is answered when it asks for a link to an output's map tiles (`mintMapTiles`). */
export type MapTilesAnswer =
    | {
        state: "ready";
        /**
         * The address of a tile, with `{z}`, `{x}` and `{y}` for its place: a
         * signed link to this Curio, which opens with no sign-in. With
         * `fromService`, the service's own address, with whichever of autk-map's
         * blanks it takes: `{reverseY}` and `{bbox-epsg-3857}` too.
         */
        urlTemplate: string;
        /** Set when a tile service holds the image: a map asks that service for its tiles, and the address never lapses. */
        fromService?: true;
        /** West, south, east and north, in degrees. */
        bounds: [number, number, number, number];
        minZoom: number;
        maxZoom: number;
        tileSize: number;
        /** The image's credit, a text and never HTML, or null when it names none. */
        attribution: string | null;
        /** How long the link lasts from when it was asked for, in seconds; none for a service's address. */
        expiresIn?: number;
    }
    /** Curio is preparing the image: the same is asked again in a moment. */
    | { state: "preparing" }
    /** No link: the answer's status (0 when none came) and why, in the server's words when it said them. */
    | { state: "refused"; status: number; code: string | null; message: string | null };

/**
 * The route a page asks for a link to *fileName*'s map tiles on: on a
 * dashboard's page the dashboard's, for a card's saved output and for what a
 * viewer's own run made; on a canvas its dataflow's, or, while the canvas has
 * no dataflow, one of its own.
 */
export function mapTilesRoute(fileName: string): string {
    const dashboard = pageDashboard() ?? dashboardRunProject(fileName);
    if (dashboard) return `/api/projects/${encodeURIComponent(dashboard)}/dashboard/map-tiles`;
    const dataflow = openDataflowId();
    return dataflow ? `/api/projects/${encodeURIComponent(dataflow)}/map-tiles` : "/api/map-tiles";
}

/**
 * Ask for a link to the map tiles of the output *fileName*, a raster or a
 * table of a raster collection's files, for an Autark map to draw; `part`
 * picks one out of a tuple, a list or a dict, and `namedBy` tells a dashboard
 * which output named a raster an Autark node handed on, as `fetchRaster`'s do.
 * A table that names an image a tile service holds is answered with that
 * service's address, given as it came. It never rejects: a request that got no
 * answer is a refusal of status 0. The link opens the image to whoever holds
 * it, so nothing here writes it to the console.
 */
export async function mintMapTiles(
    fileName: string,
    opts: { part: number | null; namedBy?: string; signal?: AbortSignal },
): Promise<MapTilesAnswer> {
    const { part, namedBy } = opts;
    let status = 0;
    let body: any = null;
    try {
        const response = await fetch(`${backendUrl()}${mapTilesRoute(fileName)}`, {
            method: "POST",
            headers: requestHeaders(getToken(), {
                ...dashboardRunHeaders(fileName),
                ...(namedBy ? dashboardRunHeaders(namedBy) : {}),
                "Content-Type": "application/json",
            }),
            body: JSON.stringify({ fileName, part, namedBy }),
            signal: opts.signal,
        });
        status = response.status;
        body = await response.json();
    } catch {
        // No answer, or one that is no JSON: the status says which.
    }
    if (status === 202) return { state: "preparing" };
    if (status === 200 && typeof body?.urlTemplate === "string" && Array.isArray(body.bounds)) {
        const fromService = body.fromService === true;
        return {
            state: "ready",
            urlTemplate: fromService ? body.urlTemplate : `${backendUrl()}${body.urlTemplate}`,
            bounds: body.bounds,
            minZoom: body.minZoom,
            maxZoom: body.maxZoom,
            tileSize: body.tileSize,
            attribution: typeof body.attribution === "string" ? body.attribution : null,
            ...(fromService ? { fromService } : { expiresIn: body.expiresIn }),
        };
    }
    return {
        state: "refused",
        status,
        code: typeof body?.error === "string" ? body.error : null,
        message: typeof body?.message === "string" ? body.message : null,
    };
}
