import { useCallback } from "react";
import { usePackagePalette } from "../../providers/packages/PackagePaletteContext";
import { BUILTIN_PACKAGE_ID } from "../../registry/packageKeys";
import type { NodeDescriptor } from "../../registry/types";
import type { RailPaletteItem } from "../menus/nodes/toolsPaletteDismiss";

type OfAPackage = Pick<NodeDescriptor, "id" | "package">;

/**
 * Where the tool rail lists *descriptor*: the palette, by the name people read
 * on it, and its tile or row there. The Model Catalog's palette lists models
 * and not their nodes, so a model's node goes by its package. Null for a node
 * of no package.
 */
export function paletteRowOf(descriptor: OfAPackage | undefined): (RailPaletteItem & { name: string }) | null {
    const pkg = descriptor?.package;
    if (!descriptor || !pkg) return null;
    if (pkg.packageId === BUILTIN_PACKAGE_ID) return { name: "Built-in nodes", palette: "builtin", item: descriptor.id };
    if (pkg.kind === "model") return { name: "Model Catalog", palette: "models", item: pkg.packageId };
    return { name: "Node Catalog", palette: "packages", item: descriptor.id };
}

/** Shows a node's tile or row in the tool rail. */
export function useShowInPalette(): (descriptor: OfAPackage | undefined) => void {
    const { setActivePackageKey, revealInPalette } = usePackagePalette();
    return useCallback(
        (descriptor) => {
            const row = paletteRowOf(descriptor);
            if (!row) return;
            // A family of forked packages shows the rows of the active one alone.
            setActivePackageKey(`${descriptor!.package!.packageId}@${descriptor!.package!.major}`);
            revealInPalette({ palette: row.palette, item: row.item });
        },
        [setActivePackageKey, revealInPalette],
    );
}
