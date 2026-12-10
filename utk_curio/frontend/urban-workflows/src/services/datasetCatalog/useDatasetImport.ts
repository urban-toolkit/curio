import { useCallback, useRef, useState } from "react";
import { notifyDatasetCatalogRefresh } from "./datasetCatalogApi";
import type { DatasetCatalogItem, DatasetDiscoverySourceInput } from "./datasetCatalogTypes";
import { landedToast } from "./landedToast";

/**
 * The ONE dataset-import pathway, shared by the Data Catalog drawer's footer
 * and the Data Catalog page's header.
 *
 * Both surfaces do the same three things and must keep doing them together:
 * register the file, fan out a catalog-refresh notification (the palette
 * provider and the dropdown hold separate caches and will not see the new row
 * otherwise), and report the count, because one OSM PBF registers one dataset
 * per layer and "Registered file.osm.pbf" would undercount it by a lot. The
 * import's note of the layers it left out follows, as a Discovery add says
 * its note (`landedToast`; "names the layers an import left out" in
 * `useDatasetCatalogDrawer.import.test.ts`).
 *
 * Import is register-only on BOTH surfaces: it adds an account-level catalog
 * item and attaches it to no dataflow. A node/dataflow link is created only by
 * an explicit install. That is why the page can offer it at all - the page has
 * no dataflow, and this import never needed one.
 */
export interface DatasetImportOptions {
  /** ``importDataset`` from ``useDatasetCatalog``; it reloads the listing. */
  importDataset: (
    file: File,
    opts?: { discoverySource?: DatasetDiscoverySourceInput },
  ) => Promise<DatasetCatalogItem | null | undefined>;
  showToast: (
    message: string,
    kind: "success" | "warning" | "error",
    options?: { action?: { label: string; onClick: () => void } },
  ) => void;
  /** Opens a dataset's details, so the toast for a single import can offer
   *  "View details" like every other toast about a dataset. */
  openDatasetDetails?: (datasetId: string) => void;
  /** Optional in-list placeholder, which only the drawer renders. */
  onBegin?: (key: string, label: string) => void;
  onEnd?: (key: string) => void;
}

export function useDatasetImport({
  importDataset,
  showToast,
  openDatasetDetails,
  onBegin,
  onEnd,
}: DatasetImportOptions) {
  const [importing, setImporting] = useState(false);
  // A second pick while the first is still in flight would double-register the
  // file and race the two reloads.
  const inFlight = useRef(false);

  const importFile = useCallback(
    async (file: File, opts?: { discoverySource?: DatasetDiscoverySourceInput }) => {
      if (inFlight.current) return null;
      inFlight.current = true;
      setImporting(true);
      // No catalog row exists yet for a brand-new import, so the placeholder is
      // the only in-list feedback until it lands.
      onBegin?.("import", file.name);
      try {
        const imported = opts ? await importDataset(file, opts) : await importDataset(file);
        notifyDatasetCatalogRefresh();
        if ((imported as { alreadyPresent?: boolean } | null | undefined)?.alreadyPresent) {
          showToast(`${file.name} is already in the Data Catalog.`, "success");
          return imported ?? null;
        }
        const count =
          (imported as { importedDatasetCount?: number } | null | undefined)
            ?.importedDatasetCount ?? 1;
        const importedId = count === 1 ? imported?.id : undefined;
        const landed = landedToast(
          count > 1
            ? `Registered ${count} datasets from ${file.name} in the Data Catalog`
            : `Registered ${file.name} in the Data Catalog`,
          (imported as { note?: string | null } | null | undefined)?.note,
        );
        if (importedId && openDatasetDetails) {
          showToast(landed.message, landed.variant, {
            action: { label: "View details", onClick: () => openDatasetDetails(importedId) },
          });
        } else {
          showToast(landed.message, landed.variant);
        }
        return imported ?? null;
      } catch (err) {
        showToast((err as Error)?.message || "Could not import dataset.", "error");
        return null;
      } finally {
        onEnd?.("import");
        inFlight.current = false;
        setImporting(false);
      }
    },
    [importDataset, showToast, openDatasetDetails, onBegin, onEnd],
  );

  return { importing, importFile };
}
