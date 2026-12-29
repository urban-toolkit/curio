import { apiFetch } from "../utils/authApi";

/** What the server knows of a coordinate system, by PROJ's own list. */
export interface CoordinateSystem {
  /**
   * The system in PROJJSON, which proj4 reads, in proj4's own type for it. An
   * axis's `unit` is `metre` or `degree`; one in any other, such as feet, is an
   * object that says it.
   */
  definition: {
    type: string;
    name: string;
    coordinate_system?: { subtype: string; axis: { name: string; direction: string; unit: string }[] };
  };
  /** Places all over the area it is for: the x and y of each in it, then where PROJ puts it in World Mercator metres (EPSG:3395). */
  places: [x: number, y: number, mapX: number, mapY: number][];
}

/** How long the server has to answer: the Map Editor's tools wait for it. */
const ANSWER_TIMEOUT_MS = 15_000;

export const coordinateSystemsApi = {
  /**
   * The system *code* names, as `EPSG:3435` or `ESRI:102003`, or null when the
   * code names none a layer of the map can be in. Fails when the server gives
   * no answer, or none within {@link ANSWER_TIMEOUT_MS}.
   */
  async read(code: string): Promise<CoordinateSystem | null> {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), ANSWER_TIMEOUT_MS);
    try {
      return await apiFetch<CoordinateSystem>(`/api/coordinate-systems/${encodeURIComponent(code)}`, { signal: stop.signal });
    } catch (error) {
      const { status } = error as { status?: number };
      if (status === 400 || status === 404) return null;
      throw error;
    } finally {
      clearTimeout(timer);
    }
  },
};
