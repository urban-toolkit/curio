import { useStreetViewPanoramaBehavior } from './streetViewPanoramaBehavior';

// `window.curio.registerBehavior` is exposed by Curio's main bundle at boot
// (src/registry/index.ts). We avoid a `declare global` for portability —
// babel-preset-typescript outside the host tsconfig refuses ambient
// declarations.
type CurioGlobal = {
  registerBehavior: (key: string, hook: any) => void;
};

function registerAll(curio: CurioGlobal) {
  curio.registerBehavior('curio.streetvision/street-view-panorama', useStreetViewPanoramaBehavior);
}

if (typeof window !== 'undefined') {
  const w = window as any;
  if (w.curio && typeof w.curio.registerBehavior === 'function') {
    registerAll(w.curio);
  } else {
    // Host hasn't published its registry yet. Stash a callback so the boot
    // sequence can drain pending registrations once `window.curio` lands.
    const pending: Array<(c: CurioGlobal) => void> = (w.__curioPendingPackages__ ??= []);
    pending.push(registerAll);
  }
}
