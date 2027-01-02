from wrf_runs import runs_of

return runs_of(
    curio_load_runs(input_0),
    domain=[!! domain !!], inner_box=[!! inner_box !!],
    output_file=curio_output_file,
)
