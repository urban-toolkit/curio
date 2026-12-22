import { apiFetch } from "../utils/authApi";

/** What the server knows of an EPSG coordinate system, by PROJ's own list. */
export interface CoordinateSystem {
  /** The system in PROJJSON, which proj4 reads. */
  definition: { type: string; name: string };
  /** Places all over the area it is for: the x and y of each in it, then where PROJ puts it on the map, in World Mercator metres (EPSG:3395). */
  places: [x: number, y: number, mapX: number, mapY: number][];
}

export const coordinateSystemsApi = {
  /**
   * The system *code* names, as `EPSG:3435`, or null when the code names none
   * a layer of the map can be in. Fails when the server gives no answer.
   */
  async read(code: string): Promise<CoordinateSystem | null> {
    try {
      return await apiFetch<CoordinateSystem>(`/api/coordinate-systems/${encodeURIComponent(code)}`);
    } catch (error) {
      const { status } = error as { status?: number };
      if (status === 400 || status === 404) return null;
      throw error;
    }
  },
};
