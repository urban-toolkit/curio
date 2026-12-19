# Sidewalk Stewards synthetic walkthrough

Use a fresh local Curio workspace. These packages reuse IDs from the working copies. The four scenes are illustrations with invented measurements. The example runs without model weights, an aerial dataset, API keys or a trained agent.

1. Import the four inner `.curio.zip` archives in **Node Catalog**. Attach all four packages to the same local project. Open `Sidewalk-Stewards.trill.json` in Curio.
2. Run **Example streets** and **Example baseline**. These replace the production loader and Tile2Net solely for this walkthrough.
3. Run **Model Studio**, then **Map Editor** and **Autark**. Look for three editable baseline copies and two invented proposal layers. Use `feature_id` for baseline edits and `proposal_id` for proposals. Keep the upstream baseline unchanged.
4. Run **Prediction previews** and open **Simple View** in gallery mode. The table contains two proposals with aligned image and overlay pairs. Try editing a copy of one feature and compare it to the unchanged preview.
5. Open **Typology Studio** and the native **Sidewalk Typology PCP**. The sample contains four windows and one illustrative candidate. The chart has an independent column for that candidate. Select the heading to find the two matching tiles. Select it again to clear.
6. On the optional local integration page, **Start audit** opens two checks. It hides the linked plot during review. Use the Autark map to inspect the combined evidence before recording a judgment. The native Map Editor must feed that map. The stock page lacks the live map adapter and cannot complete this overlay interaction. See the source guide under `docs/sidewalk-stewards/local`.
7. Leave **Street View Panorama** unconfigured to stay offline. Supplying a provider key and opening panoramas sends requests to Google.

These inputs test the interface and data connections. They provide no evidence of accuracy, recurrence across independent blocks or statistical saturation. The full source guide describes switching to georeferenced RGB imagery, a local Tile2Net baseline and the trained Stewards model.
