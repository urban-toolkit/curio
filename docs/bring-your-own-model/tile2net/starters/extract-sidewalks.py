from curio_tile2net_reference import run_tile2net

model = curio_load_model("model.vida.tile2net-reference@1")
return run_tile2net(input_0, model, curio_output_file)
