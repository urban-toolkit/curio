from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
return run_tile2net(input_0, model, curio_output_file, max_windows=int([!! max_windows !!]))
