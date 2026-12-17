from chicago_model_studio import predict_proposals

geoai = curio_load_model("model.local.geoai-buildings@1")
stewards = curio_load_model("model.sidewalk.stewards-dorchester@1")
return predict_proposals(
    input_0,
    input_1,
    geoai,
    stewards,
    model_name="Both models",
    pilot_window="262144_262143",
    minimum_score=0.5,
)
