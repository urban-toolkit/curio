from geoai_buildings import predict_buildings

model = curio_load_model("model.local.geoai-buildings@1")
return predict_buildings(
    input_0,
    model,
    model_name="GeoAI building footprints",
    pilot_window="262144_262143",
    minimum_score=0.5,
)
