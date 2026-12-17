from dorchester_sidewalk_repair import apply_model
model = curio_load_model("model.sidewalk.stewards-dorchester@1")
return apply_model(input_0, model)
