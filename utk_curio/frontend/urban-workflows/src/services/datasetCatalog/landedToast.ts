/**
 * What a toast says of a file that landed in the Data Catalog, an import's
 * (`useDatasetImport`) and a Discovery add's (`useDiscoveryAcquisition`)
 * alike: the sentence *said* and, when the import or the add left something
 * out, its note after it, as a warning ("names the layers an import left
 * out" in `useDatasetCatalogDrawer.import.test.ts`, "a download that kept
 * only some of its files says how many could not be fetched" in
 * `discoveryDownloadToast.test.tsx`).
 */
export function landedToast(
  said: string,
  note?: string | null,
): { message: string; variant: "success" | "warning" } {
  return note ? { message: `${said}; ${note}.`, variant: "warning" } : { message: `${said}.`, variant: "success" };
}
