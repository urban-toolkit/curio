The words of the short requests Curio sends a model to check it, each a request of its own that no run's conversation holds. The native-tools trial, asked while a run is prepared, asks an OpenAI-compatible model whether it calls tools natively (`chat_capabilities`, through `probe_native_tools`), offering one tool, which does nothing. The picture trial, asked the first time a run would send a model a picture, asks a model on any API whether it sees pictures (`picture_capability`, through `probe_pictures`), with a small picture of a number, which a model that sees it reads back. /monitor's AI row, apart from any run, asks each model of `--llm-endpoint-file` for one short reply each round (`model_reply_outcome`). `native-tools-trial` is the trial's message and `native-tools-trial-tool` the description of the tool it offers; in both, the code writes the tool's name where `{tool}` stands, so each keeps that place. `picture-trial` is the picture trial's question, sent with the picture; the code draws the number and reads the reply for it, so the question asks for the number alone. `reply-check` is the AI row's message. The code caps each reply at a few tokens, so each asks for a short answer.

## native-tools-trial

Call the {tool} tool.

## native-tools-trial-tool

Answer this check by calling {tool}.

## picture-trial

What number does this picture show? Reply with the number alone.

## reply-check

Reply with OK.
