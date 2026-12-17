from chicago_model_studio import predict_stewards

model = curio_load_model("model.sidewalk.stewards-dorchester@1")
return predict_stewards(input_0, input_1, model, tile="262144_262143")
