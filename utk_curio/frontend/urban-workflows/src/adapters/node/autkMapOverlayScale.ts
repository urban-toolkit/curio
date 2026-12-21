// The scale of what autk-map draws over the Autark node's map canvas: the
// arrows of `flows`, and the region or arrow a person is drawing, on the map at
// every zoom of Curio's canvas. Used by the node behavior (autkGrammarBehavior.tsx).
//
// autk-map draws them in an svg over its canvas, at positions in the pixels the
// screen shows (`getBoundingClientRect`). Curio's canvas and a dashboard scale
// their nodes with a CSS transform, so that svg counts in the pixels the node is
// laid out in (`offsetWidth`), and at any zoom but 100% the drawings sat off the
// map. Each shape autk-map adds is put in laid-out pixels here, before the page
// shows it, where it holds at every later zoom. autk-map draws its shapes anew,
// and never moves one it drew, so each is placed once.
//
// Returns a disposer. The caller calls it before replacing the canvas and on unmount.

const SHAPES = ['polyline', 'polygon', 'circle']
    .map((shape) => `.autk-selection-overlay ${shape}, .autk-draw-overlay ${shape}`).join(', ');

/** Put *shape*, drawn in displayed pixels, in laid-out ones, *scale* of them to a displayed one. */
function placeShape(shape: Element, scale: number): void {
    if (shape.localName === 'circle') {
        ['cx', 'cy'].forEach((at) => shape.setAttribute(at, String(Number(shape.getAttribute(at)) * scale)));
        return;
    }
    const points = (shape.getAttribute('points') ?? '').split(' ').map((point) => point.split(',').map(Number));
    // An arrow's head, the line after its shaft, keeps its size: its two arms move with its tip.
    const tip = shape.previousElementSibling?.localName === 'polyline' ? points[1] : null;
    shape.setAttribute('points', points
        .map((point) => point.map((at, axis) => (tip ? at + tip[axis] * (scale - 1) : at * scale)).join(','))
        .join(' '));
}

export function attachMapOverlayScale(canvas: HTMLCanvasElement): () => void {
    const placed = new WeakSet<Element>();
    const observer = new MutationObserver((records) => {
        const displayed = canvas.getBoundingClientRect().width;
        if (!(displayed > 0)) return;
        records.forEach(({ addedNodes }) => addedNodes.forEach((added) => {
            if (!(added instanceof Element)) return;
            [added, ...added.querySelectorAll(SHAPES)].forEach((shape) => {
                if (placed.has(shape) || !shape.matches(SHAPES)) return;
                placed.add(shape);
                placeShape(shape, canvas.offsetWidth / displayed);
            });
        }));
    });
    if (canvas.parentElement) observer.observe(canvas.parentElement, { childList: true, subtree: true });
    return () => observer.disconnect();
}
