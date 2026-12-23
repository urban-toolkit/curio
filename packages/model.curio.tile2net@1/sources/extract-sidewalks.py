from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
photo = curio_load_tiles(input_0, tiles=None, zoom=19, most=16 * [!! max_windows !!])
return run_tile2net(photo, model, curio_output_file, max_windows=int([!! max_windows !!]))
