import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { RailPaletteItem } from '../../components/menus/nodes/toolsPaletteDismiss';

type ShowItem = (item: RailPaletteItem) => void;

export type PackagePaletteContextValue = {
  activePackageKey: string | null;
  setActivePackageKey: (key: string | null) => void;

  /** Show an item's tile or row in the tool rail: its palette opens and scrolls
   *  to it. With no rail on the page, as in the notebook view, nothing happens. */
  revealInPalette: ShowItem;
  /** The tool rail's own: how it shows an item, while it is on the page. */
  answerReveals: (show: ShowItem | null) => void;
};

const PackagePaletteContext = createContext<PackagePaletteContextValue | null>(null);

export function PackagePaletteProvider({ children }: { children: React.ReactNode }) {
  const [activePackageKey, setActivePackageKey] = useState<string | null>(null);
  const rail = useRef<ShowItem | null>(null);
  const revealInPalette = useCallback<ShowItem>((item) => rail.current?.(item), []);
  const answerReveals = useCallback((show: ShowItem | null) => {
    rail.current = show;
  }, []);

  const value: PackagePaletteContextValue = useMemo(
    () => ({ activePackageKey, setActivePackageKey, revealInPalette, answerReveals }),
    [activePackageKey, revealInPalette, answerReveals],
  );

  return <PackagePaletteContext.Provider value={value}>{children}</PackagePaletteContext.Provider>;
}

export function usePackagePalette(): PackagePaletteContextValue {
  const ctx = useContext(PackagePaletteContext);
  if (!ctx) {
    throw new Error('usePackagePalette must be used within a PackagePaletteProvider');
  }
  return ctx;
}
