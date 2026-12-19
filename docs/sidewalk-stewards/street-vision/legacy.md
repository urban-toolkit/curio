# How the Sidewalk Stewards prototype evolved

The early package combined preparation, tile editing, suggestions and model training. Later workflows moved several responsibilities to existing Curio nodes. The table maps the original six template names to those responsibilities. It describes the design lineage. It does not imply that older project files can be imported unchanged.

| Earlier node | What it handled | Where to look in the newer workflow |
| --- | --- | --- |
| Sidewalk Preparation (previously Sidewalk Prepare) | Verified matching imagery, grid and original network inputs. Prepared a common baseline and preview context. | Data Loading supplies a georeferenced orthophoto. Tile2Net produces the original masks and pedestrian network. Preserve those outputs when preparing editable layers. |
| Sidewalk Tile Edit | Navigated tiles, drew and split edges, moved vertices and saved cumulative corrections with draft history. | Native Map Editor owns editable geometry and commit actions. Use Autark for the map. Preserve prior drafts and network exports before migrating. The editor has its own history format. |
| Sidewalk Suggestion Gallery | Displayed candidate examples and passed selected polygons to the learning workflow. | Simple View presents model proposals. Model Studio controls proposal selection. Reviewed training labels and model predictions have different roles. |
| Sidewalk Model Studio | Used explicit labels for training and application and supplied prediction drafts to the editor. | Model Studio separates training from application. Selected proposals go to Map Editor for review and commit. |
| Map Sources | Kept the prepared map context independent of changing gallery selections. | Feed baseline layers to Autark independently of prediction selection. An empty gallery should leave the underlying map intact. |
| Suggestion Previews | Converted candidate imagery to rows for the native viewer. | The prediction preview adapter supplies gallery rows to the native viewer when the workflow requires a conversion. |

**Other historical pieces.** Street View Context evolved into the optional Street View Panorama package. The separate Street View Fetcher depended on retired server routes. Use the Discovery Catalog for stored street imagery. Typology Review evolved into Typology Studio, with native parallel coordinates for exploring linked selections. Reviewing mapping patterns and editing the underlying geometry remain separate actions.

**Compatibility.** Early map handoff experiments assumed a click event distinguished a concrete hit from a cleared or aggregate selection. Stock keyed selections describe selected rows. Preserve that distinction, especially when a user selects several tiles. Direct map picking and camera markers require the additional live map interface in working copies that expose it. The selection-based Panorama input works without that interface.
