The words of the short requests Curio sends a model to check it, apart from any agent's run. The native-tools trial asks an OpenAI-compatible model whether it calls tools natively (`chat_capabilities`, through `probe_native_tools`), offering one tool, which does nothing. /monitor's AI row asks each model of `--llm-endpoint-file` for one short reply each round (`model_reply_outcome`). `native-tools-trial` is the trial's message and `native-tools-trial-tool` the description of the tool it offers; both name the tool ping, as the code names it. `reply-check` is the AI row's message. The code caps each reply at a few tokens, so each asks for a short answer.

## native-tools-trial

Call the ping tool.

## native-tools-trial-tool

Answer this check by calling ping.

## reply-check

Reply with OK.
