The words of the short requests Curio sends a model to check it, each a request of its own that no run's conversation holds. The native-tools trial, asked while a run is prepared, asks an OpenAI-compatible model whether it calls tools natively (`chat_capabilities`, through `probe_native_tools`), offering one tool, which does nothing. /monitor's AI row, apart from any run, asks each model of `--llm-endpoint-file` for one short reply each round (`model_reply_outcome`). `native-tools-trial` is the trial's message and `native-tools-trial-tool` the description of the tool it offers; in both, the code writes the tool's name where `{tool}` stands, so each keeps that place. `reply-check` is the AI row's message. The code caps each reply at a few tokens, so each asks for a short answer.

## native-tools-trial

Call the {tool} tool.

## native-tools-trial-tool

Answer this check by calling {tool}.

## reply-check

Reply with OK.
