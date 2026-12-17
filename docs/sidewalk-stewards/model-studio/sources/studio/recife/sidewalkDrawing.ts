import type {Position} from 'geojson';
export interface DrawClick {point:Position;screen:[number,number];}
export type PendingDraw={clicks:DrawClick[];timer:ReturnType<typeof setTimeout>}|null;
/** Tile Edit's 220ms click/double-click disambiguation, shared with polygon drawing. */
export function queueDrawClick(pendingDraw:{current:PendingDraw},click:DrawClick,commit:(clicks:DrawClick[])=>void){
 const screen=click.screen;
    const arm = (clicks: DrawClick[]) => {
      const timer = setTimeout(() => { pendingDraw.current = null; commit(clicks); }, 220);
      pendingDraw.current = { clicks, timer };
    };
    const pending = pendingDraw.current;
    if (pending) {
      clearTimeout(pending.timer);
      const last = pending.clicks.at(-1)!;
      if (Math.hypot(last.screen[0] - screen[0], last.screen[1] - screen[1]) < 8) {
        arm([...pending.clicks, click]);
        return;
      }
      pendingDraw.current = null;
      commit(pending.clicks);
    }
    arm([click]);
}
export function cancelDrawClick(pendingDraw:{current:PendingDraw}){if(pendingDraw.current)clearTimeout(pendingDraw.current.timer);pendingDraw.current=null;}

export function snapRenderedEndpoint(point:Position,endpoints:Position[],rect:Pick<DOMRect,'width'|'height'>|null|undefined,toView:(p:Position)=>number[],exclude?:Position):Position{
 if(!rect?.width||!rect.height)return point;
    // Stewards snaps through rendered node hits. The SVG equivalent is a
    // stable eight CSS-pixel hit radius at the current editor zoom.
    let best: Position | null = null; let distance = 8;
    for (const endpoint of endpoints) {
      if (exclude && coordinateKey(endpoint) === coordinateKey(exclude)) continue;
      const a = toView(endpoint);
      const b = toView(point);
      const nextDistance = Math.hypot((a[0] - b[0]) * rect.width / 1000, (a[1] - b[1]) * rect.height / 1000);
      if (nextDistance <= distance) { best = endpoint; distance = nextDistance; }
    }
    return best ?? point;
}
export const coordinateKey=(point:Position)=>`${Math.round(point[0]*1e8)/1e8},${Math.round(point[1]*1e8)/1e8}`;
