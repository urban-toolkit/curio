"""Where text leaves the server, for ``test_key_sink_guard.py``.

A sink primitive is a call in ``agents/``, ``discovery/``, ``execution/``,
``runs/``, ``collaboration/`` or ``common/`` under ``utk_curio/backend/app/``
that keeps text in a file, tells the room, streams a response, sets up a log
handler, asks a model, writes a run's or a discovery job's row, or reads a
saved key, or a blueprint whose JSON answers pass no
``sink_keys.scrubbed_response`` (the test's finder says which). Each one
lies in a choke (:data:`CHOKES`), or has a one-line reason (:data:`REASONS`):
why it carries no member's saved key, or which choke feeds it, named as
``X, a choke``.

A choke is a function that takes every whole saved key of a dataflow's
members out of the text it passes on (``common/sink_keys.py``): where text
is kept or sent, and where a call that sends a key gets its answer or its
failure. A choke is keyed ``(file, function)``, a reason
``(file, function, text)``: *file* is the module's path under ``app/``,
*function* the dotted name of the function the call lies in (``"<module>"``
outside any), and *text* the call's source with each run of white space one
space. A call in a function nested in a choke lies in that choke.
"""

#: Each choke and what it scrubs.
CHOKES = {
    # Where text is kept or sent.
    ("agents/repositories/sessions.py", "append_turns"):
        "the chat turns it adds to a session file",
    ("agents/repositories/sessions.py", "_set_part_status"):
        "the fields a part of a chat turn takes",
    ("agents/application/turns/turn_jobs.py", "_publish"):
        "a turn's event, as kept, as its followers get it and as the room hears it",
    ("agents/routes/solve.py", "_events_stream"):
        "the events of a Solve, a node check, Build & validate and a run through a node",
    ("common/job_registry.py", "JobRegistry.publish"):
        "a job's event, as kept for replay and as its followers get it",
    ("common/sink_keys.py", "scrubbed_response"):
        "the JSON answers of the agents', discovery's, media's, runs' and dashboard runs' blueprints",
    ("execution/runtime_journal.py", "record_execution"):
        "what a server run printed, before the journal keeps its ends",
    ("execution/runtime_journal.py", "record_browser_execution"):
        "what a tab said of a run, before the journal keeps its end",
    ("collaboration/dataflow_docs.py", "write"):
        "the texts an agent writes into a dataflow's doc, and so its file and history",
    ("runs/repositories.py", "update_run"):
        "a run's error",
    ("runs/repositories.py", "update_step"):
        "what a step printed, its skip reason and its install warnings, before the row keeps their ends",
    ("discovery/application/jobs.py", "JobStore.finish"):
        "the fields a discovery job ends with, its error and stage message among them",
    ("discovery/application/jobs.py", "DownloadJob.to_row"):
        "a discovery job's row, as its account reads it",
    # Where a call sends a key: what it returns or raises.
    ("agents/infrastructure/providers.py", "run_chat_turn"):
        "the messages a model reads, and the failure of a call with a key",
    ("agents/infrastructure/providers.py", "stream_chat_turn"):
        "the messages a model reads, and the failure of a call with a key",
    ("agents/infrastructure/egress.py", "fetch"):
        "a fetched page's answer, its URLs and headers, and its failure",
    ("agents/infrastructure/egress.py", "download"):
        "a download's URLs and headers, and its failure",
    ("discovery/infrastructure/transport.py", "CredentialedTransport.json_get"):
        "a source's JSON answer and its failure",
    ("discovery/infrastructure/transport.py", "CredentialedTransport.get_page"):
        "a source's page and its failure",
    ("discovery/infrastructure/transport.py", "CredentialedTransport.download"):
        "a source download's URLs and headers, and its failure",
    ("execution/runner.py", "run_through_node"):
        "the sandbox's answer to a server run, and its failure",
    ("execution/node_exec.py", "_execute"):
        "the sandbox's answer to a Play",
}

#: Each sink primitive outside the chokes, and why it carries no member's
#: saved key or which choke feeds it.
REASONS = {
    # agents/
    ('agents/application/askers.py', 'saved_key_values', 'store.resolve(keys_of, [ref.name for ref in store.list(keys_of)], touch=False)'):
        "values used only to take saved keys out of summaries of what runs read",
    ('agents/application/dashboard_tries.py', 'try_', 'askers.saved_key_values(keys_of)'):
        "values used only to take saved keys out of the summaries of what a dashboard's try made",
    ('agents/application/dataflow_tries.py', 'for_a_check', 'agents_askers.saved_key_values(person)'):
        "values used only to take saved keys out of the run the builders' check is handed",
    ('agents/application/dataflow_tries.py', '_tried', 'agents_askers.saved_key_values(person)'):
        "values used only to take saved keys out of what a try answers",
    ('agents/application/networks.py', 'find', 'askers.saved_key_values(askers.keys_account(user_key, who["asker"]))'):
        "values used only to take saved keys out of the answers and refusals of a network's check and its fixes",
    ('agents/application/delegation.py', '_ask_child._ask', 'providers.run_chat_turn( child.config, [system_message, *turns], usage_out=usage_sink, **extra, )'):
        "sent through providers.run_chat_turn, a choke",
    ('agents/application/node_outputs.py', 'to_read', 'askers.saved_key_values(askers.keys_account(user_key, reader))'):
        "values used only to take saved keys out of a node output's summary",
    ('agents/application/output_pictures.py', '_row_file', 'askers.saved_key_values(askers.keys_account(user_key, source.reader))'):
        "values used only to take saved keys out of the column names node.output.picture's answer names",
    ('agents/application/output_rows.py', 'read', 'askers.saved_key_values(askers.keys_account(user_key, reader))'):
        "values used only to take saved keys out of the rows node.output.read answers",
    ('agents/application/package_calls.py', 'find_output', 'askers.saved_key_values(askers.keys_account(user_key, who["asker"]))'):
        "values used only to take saved keys out of the answers and refusals of a package's tool",
    ('agents/application/proposals/view_selects.py', '_mint', 'askers.saved_key_values(askers.keys_account(user_key, who["asker"]))'):
        "values used only to take saved keys out of the values a selection names",
    ('agents/application/skill_lifecycle.py', '_zip_members', 'safe_archive.copy_member(archive, info, dest, budget)'):
        "unpacks a skill zip a person uploads, to read it; no agent or model text",
    ('agents/application/skill_lifecycle.py', '_staged', 'target.write_bytes(data)'):
        "stages the files of a skill a person uploads, for its review",
    ('agents/application/solve/batch.py', 'SolveBatch.schema_of_artifact', 'agents_grounding._saved_key_values( agents_grounding._keys_of(self.solve_ground, self.user_key, self.acting_user), )'):
        "values used only to take saved keys out of an artifact's summary",
    ('agents/application/solve/batch.py', 'SolveBatch._run_verified_worker', 'agents_grounding._exec_secrets_resolver( agents_grounding._keys_of(self.solve_ground, self.user_key, self.acting_user))'):
        "its values go with a check's run to runner.run_through_node, a choke",
    ('agents/application/solve/fed_tables.py', 'arriving', 'agents_grounding._saved_key_values( agents_grounding._keys_of(loop.grounding_base, loop.user_key, loop.acting_user))'):
        "values used only to take saved keys out of the names a refusal tells",
    ('agents/application/solve/node_solve.py', '_run_node_loop', 'agents_grounding._exec_secrets_resolver(keys)'):
        "its values go with a check's run to runner.run_through_node, a choke",
    ('agents/application/solve/rounds.py', '_keys_held_back', 'source_grounding.key_for(ctx, name, u)'):
        "a saved key's reference (name, host), tested for None; no value is read",
    ('agents/application/solve/session.py', '_artifact_summary_fn._summary', 'agents_grounding._saved_key_values(keys_account)'):
        "values used only to take saved keys out of an artifact's summary",
    ('agents/application/solve/validate.py', '_validate_events', 'agents_grounding._exec_secrets_resolver( agents_grounding._keys_of(None, user_key, acting_user))'):
        "its values go with a check's run to runner.run_through_node, a choke",
    ('agents/application/solve/verified_loop.py', 'VerifiedRounds._datasets_read', 'agents_grounding._saved_key_values( agents_grounding._keys_of(self.grounding_base, self.user_key, self.acting_user), )'):
        "values used only to take saved keys out of the read datasets' summaries",
    ('agents/application/source_grounding.py', 'secret_for_host', 'key_for(ctx, name, url)'):
        "a saved key's reference (name, host), never its value",
    ('agents/application/turns/grounding.py', '_grounding_context', '_exec_secrets_resolver(keys)'):
        "values go only to keyed probes by egress.fetch, a choke; outcomes redacted",
    ('agents/application/turns/grounding.py', '_exec_secrets_resolver._resolve', 'default_store().resolve(user_key, names, touch=touch)'):
        "values go to runner.run_through_node or egress.fetch, chokes, or redact a kept text",
    ('agents/application/turns/grounding.py', '_saved_key_values', 'agents_askers.saved_key_values(user_key)'):
        "values used only to take saved keys out of summaries of what runs read",
    ('agents/application/turns/titles.py', '_turn_text', 'agents_providers.run_chat_turn(config, messages, **kwargs)'):
        "sent through providers.run_chat_turn, a choke",
    ('agents/application/turns/turn_jobs.py', '_tell_chat_changed', '_chats_word.tell(project_id, attachment_id)'):
        "tells the editors' tabs a dataflow id and chat ids only",
    ('agents/application/turns/turn_loop.py', 'AttachmentTurn._blocking_round', 'agents_providers.run_chat_turn( self.config, self.conversation.messages, usage_out=self.usage_sink, **self.offered, )'):
        "sent through providers.run_chat_turn, a choke",
    ('agents/application/turns/turn_loop.py', 'AttachmentTurn._streaming_round', 'agents_providers.stream_chat_turn( self.config, self.conversation.messages, usage_out=self.usage_sink, finish=finish, **self.offered, )'):
        "sent through providers.stream_chat_turn, a choke",
    ('agents/evaluation/export.py', 'write_jsonl', 'target.open("w", encoding="utf-8")'):
        "writes shipped prompt fixtures for agent_eval.py, an operator's tool",
    ('agents/evaluation/grader_truth.py', 'write_outputs', '(out / "reply.md").write_text(answer.reply + "\\n", encoding="utf-8")'):
        "writes a skill's shipped golden answer for an operator's grader",
    ('agents/evaluation/grader_truth.py', 'write_outputs', '(out / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")'):
        "writes a skill's shipped golden answer for an operator's grader",
    ('agents/evaluation/report.py', 'RunReport.write', 'json_path.write_text( json.dumps(self.as_dict(secret_values=secret_values), indent=2) + "\\n", encoding="utf-8", )'):
        "agent_eval.py's report, an operator's tool: what its account read through scrubbed_response, a choke",
    ('agents/evaluation/report.py', 'RunReport.write', 'markdown_path.write_text(self.as_markdown(), encoding="utf-8")'):
        "agent_eval.py's summary, an operator's tool: scores, counts, model names and notes",
    ('agents/infrastructure/agent_skills.py', 'AgentSkillStore._locked', 'owner_only_file.locked( self._user_dir(user_key), STORE_FILENAME, namespace=_LOCK_NAMESPACE, key=user_key )'):
        "takes the store's lock file; writes no text",
    ('agents/infrastructure/agent_skills.py', 'AgentSkillStore._write', 'owner_only_file.write_json(self.path(user_key), doc)'):
        "writes an account's skill choices for its agents: names only, 0600",
    ('agents/infrastructure/llm_configs.py', 'LlmConfigStore._locked', 'owner_only_file.locked( self._user_dir(user_key), STORE_FILENAME, namespace=_LOCK_NAMESPACE, key=user_key )'):
        "takes the store's lock file; writes no text",
    ('agents/infrastructure/llm_configs.py', 'LlmConfigStore._write', 'owner_only_file.write_json(self.path(user_key), doc)'):
        "writes the LLM key store itself, 0600, read only by its owner",
    ('agents/infrastructure/provider_config.py', 'deployment_endpoint', 'deployment_endpoints()'):
        "Curio's own endpoints; their keys go only to providers.run_chat_turn or stream_chat_turn, chokes",
    ('agents/infrastructure/provider_config.py', 'pick_refusal', 'deployment_endpoints()'):
        "names Curio's endpoints and models in a refusal, never their keys",
    ('agents/infrastructure/provider_config.py', 'deployment_config', 'deployment_endpoints()'):
        "Curio's own endpoint, whose key goes only to providers.run_chat_turn or stream_chat_turn, chokes",
    ('agents/infrastructure/provider_config.py', '_deployment_payload', 'deployment_endpoints()'):
        "lists Curio's endpoint names and models, never their keys",
    ('agents/infrastructure/provider_config.py', 'deployment_endpoint_configs', 'deployment_endpoints()'):
        "Curio's own endpoints for /monitor's status row: each key goes only to its own endpoint's model listing, "
        "read back as a code by its failure's kind, never its text",
    ('agents/infrastructure/provider_config.py', 'deployment_model_configs', 'deployment_endpoints()'):
        "Curio's own models for /monitor's AI row: each key goes only to its own endpoint's one short reply, "
        "read back as a code by its failure's kind, never its text",
    ('agents/infrastructure/providers.py', 'run_chat_completion', 'run_chat_turn(config, messages, max_output_tokens, usage_out)'):
        "calls run_chat_turn, a choke",
    ('agents/infrastructure/providers.py', 'stream_chat_completion', 'stream_chat_turn(config, messages, max_output_tokens, usage_out)'):
        "calls stream_chat_turn, a choke",
    ('agents/repositories/catalog_settings.py', 'update', 'exclusive_lock(path.parent / f".{_FILENAME}.lock", namespace=_LOCK_NAMESPACE, key=user_key)'):
        "takes the settings' lock file; writes no text",
    ('agents/repositories/catalog_settings.py', 'update', 'tmp.write_text( json.dumps({"version": _SCHEMA_VERSION, "values": stored}, indent=2, ensure_ascii=False), encoding="utf-8", )'):
        "writes an account's catalog settings, each checked against its contract",
    ('agents/repositories/imports.py', 'save_imported_agents', 'tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")'):
        "writes the coordinates of the agents an account added: ids only",
    ('agents/repositories/imports.py', 'seeding', 'exclusive_lock(path.parent / f".{_FILENAME}.lock", namespace=_SEED_LOCK_NAMESPACE, key=str(user_key))'):
        "takes the imports' lock file; writes no text",
    ('agents/repositories/ledger.py', '_locked', 'open(directory / ".lock", "a+")'):
        "opens the ledger's lock file to lock it; writes no text",
    ('agents/repositories/ledger.py', '_append', 'open(path, "a", encoding="utf-8")'):
        "writes ids, times, statuses and token counts only",
    ('agents/repositories/model_catalog.py', '_changing', 'exclusive_lock(folder / f".{filename}.lock", namespace="model-catalog", key=f"{user_key}/{filename}")'):
        "takes the model catalog's lock file; writes no text",
    ('agents/repositories/model_catalog.py', '_write_whole', 'tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")'):
        "the model ids a provider listed and what each was found to do, in the account's own folder",
    ('agents/repositories/sessions.py', '_writing', 'exclusive_lock(folder / ".sessions.lock", namespace="agent-sessions", key=f"{user_key}/{project_id}")'):
        "takes the chats' lock file; writes no text",
    ('agents/repositories/sessions.py', '_write', 'tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")'):
        "fed by append_turns and _set_part_status, chokes, and clear_turns, which keeps no turn",
    ('agents/repositories/sessions.py', 'clear_turns', '_write(path, session_id, attachment_id, [], clears)'):
        "writes an emptied chat: its ids and clear count, no turn",
    ('agents/repositories/storage.py', 'writing', 'exclusive_lock(folder / ".agents.lock", namespace=_WRITE_LOCK_NAMESPACE, key=str(user_key))'):
        "takes the agents' lock file; writes no text",
    ('agents/repositories/storage.py', 'write_folder_atomic', 'dest.write_bytes(content)'):
        "writes agent and skill folders a person imported or copied from a catalog",
    ('agents/repositories/storage.py', 'write_folder_atomic', 'dest.write_text(content, encoding="utf-8")'):
        "writes agent and skill folders a person imported or copied from a catalog",
    ('agents/repositories/view_pictures.py', '_write', 'tmp.write_bytes(data)'):
        "a PNG the asker's tab drew of a chart or a map, as it came, and its record: ids, the asker's name, its size",
    ('agents/routes/attachments.py', 'attach_job_stream', 'Response( stream_with_context(_sse()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}, )'):
        "replays a job's events, fed only by JobRegistry.publish, a choke",
    ('agents/routes/attachments.py', 'attach_job_stream', 'stream_with_context(_sse())'):
        "replays a job's events, fed only by JobRegistry.publish, a choke",
    ('agents/routes/catalog.py', 'list_provider_models', 'agents_llm_configs.default_store().record(user_key, config_id)'):
        "the account's own LLM key, sent only to list its own provider's models",
    ('agents/routes/llm.py', 'put_llm_default', 'agents_provider_config.deployment_endpoints()'):
        "checks a pick against Curio's endpoint names and models only",
    ('agents/routes/llm.py', 'put_llm_assignments', 'agents_provider_config.deployment_endpoints()'):
        "checks a pick against Curio's endpoint names and models only",
    ('agents/routes/turns.py', '_event_stream', 'Response( stream_with_context(_sse()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}, )'):
        "turn events kept and sent by turn_jobs._publish, a choke, and the asker's own message",
    ('agents/routes/turns.py', '_event_stream', 'stream_with_context(_sse())'):
        "turn events kept and sent by turn_jobs._publish, a choke, and the asker's own message",
    # discovery/
    ('discovery/application/acquire.py', 'DiscoveryAcquire.acquire', 'open(tmp_path, "wb")'):
        "bytes of a download through CredentialedTransport.download, a choke",
    ('discovery/application/archives.py', '_gunzip', 'safe_archive.gunzip(archive, dest, caps(), name=name, check=check)'):
        "unpacks a person's upload, or a source's download through CredentialedTransport.download, a choke",
    ('discovery/application/archives.py', '_copy', 'safe_archive.copy_member(zf, info, dest, budget, check=check)'):
        "unpacks a person's upload, or a source's download through CredentialedTransport.download, a choke",
    ('discovery/application/bucket_mount_sources.py', 'BucketMountSources._held_across_processes', 'file_locks.interprocess_lock(_lock_file(name))'):
        "takes a start's lock file for a mount; writes no text",
    ('discovery/application/cache_collection.py', 'writing', 'exclusive_lock( media_dirs.cache_lock(user_key, dataset_id), namespace="collection-cache", key=f"{user_key}/{dataset_id}", )'):
        "takes the cache's lock file; writes no text",
    ('discovery/application/cache_collection.py', 'room_for', 'interprocess_lock(lock)'):
        "takes a cache room's lock file; writes no text",
    ('discovery/application/cache_collection.py', '_room_held', 'exclusive_lock(lock, namespace="media-room", key=user_key)'):
        "takes the media room's lock file; writes no text",
    ('discovery/application/cache_collection.py', '_keep', 'part.write_text(json.dumps(reserved, sort_keys=True), encoding="utf-8")'):
        "writes byte counts by cache key only",
    ('discovery/application/cache_collection.py', '_open_part', 'os.fdopen(fd, "wb")'):
        "a collection file's bytes, through CredentialedTransport.download, a choke, or a mount",
    ('discovery/application/index_collection.py', '_table_file', 'target.open("wb")'):
        "a metadata table's bytes, through CredentialedTransport.download, a choke, or a mount",
    ('discovery/application/jobs.py', 'JobStore.cancel', 'job.stage_message = "Cancelling…"'):
        "a fixed word",
    ('discovery/application/media.py', '_render', 'os.fdopen(fd, "wb")'):
        "a thumbnail's JPEG bytes",
    ('discovery/application/model_acquire.py', 'ModelAcquire._fetch', 'part.open("wb")'):
        "bytes of a model's file through CredentialedTransport.download, a choke",
    ('discovery/application/scan.py', 'ListingCache._run', 'state.error = f"{exc}"[:300] or type(exc).__name__'):
        "a scan's failure; a keyed source answers through CredentialedTransport.json_get or get_page, chokes",
    ('discovery/application/source_tiles.py', '<module>', 'Blueprint("source_tiles", __name__, url_prefix=PREFIX)'):
        "answers another backend process of the start over 127.0.0.1, signed; never a person",
    ('discovery/application/storage_acquire.py', 'StorageAcquire._copy', 'dest.open("wb")'):
        "bytes of a source's file, read in place from its bucket mount",
    ('discovery/application/storage_acquire.py', 'StorageAcquire._copy_remote', 'dest.open("wb")'):
        "bytes of a source's file through CredentialedTransport.download, a choke",
    ('discovery/infrastructure/credentials.py', 'own_key', 'source_keys.value_for(user, secret_id)'):
        "read for key_for, whose value only credential_header passes on, to CredentialedTransport",
    ('discovery/infrastructure/credentials.py', 'key_for', 'own_key(user, auth.secret_id)'):
        "the account's own key, returned to credential_header and has_key only",
    ('discovery/infrastructure/credentials.py', 'key_for', 'deployment_key(auth)'):
        "the operator's key, returned to credential_header and has_key only",
    ('discovery/infrastructure/credentials.py', 'has_key', 'key_for(user, auth)'):
        "tests that a key is there; its value goes nowhere",
    ('discovery/infrastructure/credentials.py', 'credential_header', 'key_for(user, auth)'):
        "made into the header sent only by CredentialedTransport.json_get, get_page and download, chokes",
    ('discovery/infrastructure/credentials.py', 'key_rows', 'deployment_key(m.auth)'):
        "tests that the operator set a key; its value goes nowhere",
    ('discovery/infrastructure/parquet_area.py', '_written', 'path.write_bytes(data)'):
        "bytes of a remote Parquet file through CredentialedTransport.download, a choke",
    ('discovery/providers/google_streetview.py', 'GoogleStreetViewService.load', 'part.open("wb")'):
        "image bytes through CredentialedTransport.download, a choke",
    ('discovery/providers/mapillary.py', 'MapillaryService._download', 'part.open("wb")'):
        "image bytes through CredentialedTransport.download, a choke",
    ('discovery/providers/mapillary.py', 'MapillaryService._features', 'path.write_text( json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")), encoding="utf-8", )'):
        "map features answered through CredentialedTransport.json_get, a choke",
    ('discovery/service.py', 'DiscoveryService._credential_for', 'credentials.credential_header(self.user, manifest)'):
        "handed to CredentialedTransport.for_source, which alone sends it",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job.stage_message = ( "Reading the files…" if manifest.is_storage else "Adding to your Data Catalog…" if manifest.provider.type == "request" else f"Contacting {manifest.name}…" if manifest.is_service or manifest.is_model else "Contacting the portal…" )'):
        "fixed words and the source's manifest name",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run._progress', 'job.stage_message = "Copying…" if manifest.is_storage else "Downloading…"'):
        "fixed words",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run._stage', 'job.stage_message = message'):
        "progress words Curio composes, with counts and paths listed through CredentialedTransport",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish( job, "completed", model=result["model"], dependencies=result.get("dependencies"), already_present=result["alreadyPresent"], unchanged=result["unchanged"], stage_message="Added to your Model Catalog", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish( job, "completed", dataset=dataset, dataset_id=dataset.get("id"), already_present=result["alreadyPresent"], unchanged=result["unchanged"], note=note, stage_message="Added to your Data Catalog" + (f"; {note}" if note else ""), )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish(job, "cancelled", stage_message="Cancelled")'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish( job, "failed", error=str(exc), stage_message="Failed" )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish( job, "refused", error=f"refused by the egress policy: {exc}", stage_message="Refused", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_acquire._run', 'job_store.jobs.finish( job, "failed", error=_failure_words(_failure_text(exc), user_key), stage_message="Failed", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job.stage_message = "Caching files…"'):
        "fixed words",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job_store.jobs.finish( job, "completed", dataset=item, dataset_id=dataset_id, stage_message=f"{result[\'total\']:,} files on this machine", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job_store.jobs.finish(job, "cancelled", stage_message="Cancelled")'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job_store.jobs.finish(job, "failed", error=str(exc), stage_message="Failed")'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job_store.jobs.finish( job, "refused", error=f"refused by the egress policy: {exc}", stage_message="Refused", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', 'DiscoveryService.start_cache._run', 'job_store.jobs.finish( job, "failed", error=_failure_words(_failure_text(exc), user_key), stage_message="Failed", )'):
        "handed to JobStore.finish, a choke",
    ('discovery/service.py', '_start', 'job_store.jobs.finish(job, "failed", error=_failure_words(f"{exc}", user_key), stage_message="Failed")'):
        "handed to JobStore.finish, a choke",
    # execution/
    ('execution/server_runs_store.py', 'note', 'owner_only_file.ensure_private_dir(server_runs.root())'):
        "makes a folder; no text",
    ('execution/server_runs_store.py', 'note', 'owner_only_file.ensure_private_dir(_note_of(name).parent)'):
        "makes a folder; no text",
    ('execution/server_runs_store.py', 'note', 'owner_only_file.write_json(_note_of(name), asked, compact=True)'):
        "the setup a run read from a stored output, kept to ask its server again and told to nobody else",
    ('execution/node_exec.py', 'resolve_secrets', 'default_store().resolve(user_key, names, touch=touch)'):
        "a Play's keys, sent to the sandbox, whose answer comes back through _execute, a choke",
    # runs/
    ('runs/kept.py', 'keep._apply', 'db.session.add(entry)'):
        "a kept output's row: ids, its artifact's path and type, sizes",
    ('runs/repositories.py', 'create_run._apply', 'db.session.add(run)'):
        "a new run's row and its steps': ids, the trigger, node labels and types; no run's text",
    ('runs/routes.py', 'start_run', 'roles.tell_editors(project_id, "run_started", { "projectId": project_id, "runId": run.id, "userId": g.user.id, })'):
        "tells the editors' tabs a dataflow id, a run id and an account's id only",
    ('runs/routes.py', 'stream_run', 'Response( stream_with_context(_sse()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}, )'):
        "a run's events from JobRegistry.publish or its rows, written by chokes or as fixed words",
    ('runs/routes.py', 'stream_run', 'stream_with_context(_sse())'):
        "a run's events from JobRegistry.publish or its rows, written by chokes or as fixed words",
    ('runs/service.py', 'start_run', 'runs_repo.create_run( project_id=project_id, user_id=user.id, trigger=trigger or ("node" if target_node_id else "auto" if plan.target_node_ids else "all"), target_node_id=target_node_id, target_node_ids=plan.target_node_ids, rerun_of=rerun_of, spec_revision=current, boot_id=jobs.BOOT_ID, steps=[ {"node_id": s.node_id, "label": s.label, "node_type": s.node_type, "level": s.level, "role": s.role} for s in plan.steps.values() ], )'):
        "a new run's row: ids, the trigger and the plan's node labels and types; no run's text",
    ('runs/service.py', 'start_run', 'runs_repo.update_run( run_id, status="cancelled", error=failure_text(exc, _token_taken_out(token)), finished_at=datetime.now(timezone.utc), )'):
        "handed to runs_repo.update_run, a choke",
    ('runs/service.py', '_run_thread', 'runs_repo.update_run(run_id, status="running", started_at=datetime.now(timezone.utc))'):
        "handed to runs_repo.update_run, a choke",
    ('runs/service.py', '_run_thread', 'runs_repo.update_step( run_id, payload["nodeId"], status="running", started_at=_at(payload["startedAt"]), )'):
        "handed to runs_repo.update_step, a choke",
    ('runs/service.py', '_run_thread', 'runs_repo.update_step(run_id, step.node_id, install_warnings=json.dumps(warnings))'):
        "handed to runs_repo.update_step, a choke",
    ('runs/service.py', '_run_thread', 'runs_repo.update_run( run_id, status=payload["status"], finished_at=datetime.now(timezone.utc), ok_count=payload["ok"], failed_count=payload["failed"], skipped_count=payload["skipped"], waiting_count=payload["waiting"], )'):
        "handed to runs_repo.update_run, a choke",
    ('runs/service.py', '_run_thread', 'runs_repo.update_run( run_id, status="failed", finished_at=datetime.now(timezone.utc), error=f"The run stopped: {type(exc).__name__}: {failure_text(exc, _token_taken_out(token))}", )'):
        "handed to runs_repo.update_run, a choke",
    ('runs/service.py', '_record_step', 'runs_repo.update_step(run_id, step.node_id, **fields)'):
        "handed to runs_repo.update_step, a choke",
    ('runs/service.py', 'report_browser_step', 'runs_repo.update_step( run_id, node_id, status=status, finished_at=datetime.now(timezone.utc), stderr_tail=_reported(user, run, step, message) if status == "error" else None, skip_reason=None, )'):
        "handed to runs_repo.update_step, a choke",
    ('runs/service.py', 'report_browser_step', 'runs_repo.update_run(run_id, **fields)'):
        "handed to runs_repo.update_run, a choke",
    ('runs/viewer_routes.py', 'stream', 'Response( stream_with_context(_sse()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}, )'):
        "a dashboard run's events, fed only by JobRegistry.publish, a choke",
    ('runs/viewer_routes.py', 'stream', 'stream_with_context(_sse())'):
        "a dashboard run's events, fed only by JobRegistry.publish, a choke",
    # collaboration/
    ('collaboration/agent_peers.py', '_emit', 'sio.emit(event, payload, to=room, namespace=COLLAB_NAMESPACE)'):
        "an agent's presence, locks and counts of what it did: names and ids",
    ('collaboration/client_ids.py', 'Bindings.sync', 'open(self.path, "a", encoding="utf-8")'):
        "opens the bindings file to sync it to disk; writes no text",
    ('collaboration/client_ids.py', 'Bindings._append', 'open(self.path, "ab", buffering=0)'):
        "writes which person holds a doc's client id: ids only",
    ('collaboration/client_ids.py', 'Bindings._rewrite', 'open(partial, "w", encoding="utf-8")'):
        "rewrites which person holds each client id: ids only",
    ('collaboration/dataflow_docs.py', '_write_atomically', 'tmp.write_bytes(data)'):
        "the doc's pointer and checkpoints; agents change the doc only through write, a choke",
    ('collaboration/dataflow_docs.py', '_append', 'open(path, "ab", buffering=0)'):
        "the doc's log: tabs' own edits, and agents' only through write, a choke",
    ('collaboration/dataflow_docs.py', '_tell_datasets', '_attachments_word.tell(entry.project_id)'):
        "tells the editors' tabs a dataflow id only",
    ('collaboration/dataflow_docs.py', '_reload_replaced', 'sio.emit(RELOAD_EVENT, {"projectId": entry.project_id, "docId": entry.doc_id}, to=sid, namespace=COLLAB_NAMESPACE)'):
        "tells a tab a dataflow id and a doc id only",
    ('collaboration/dataflow_docs.py', '_tell_attachments', '_attachments_word.tell(project_id)'):
        "tells the editors' tabs a dataflow id only",
    ('collaboration/dataflow_docs.py', '_send_kept', 'sio.emit(KEPT_EVENT, message, to=sid, namespace=COLLAB_NAMESPACE)'):
        "answers a tab with counts, clocks and refusal codes only",
    ('collaboration/dataflow_docs.py', '_tell', 'sio.emit(CONNECTION_DROPPED_EVENT, notice, to=drawer, namespace=COLLAB_NAMESPACE)'):
        "tells a tab the connections a merge took out, by id",
    ('collaboration/events.py', 'register._disconnect', 'sio.emit( "user_left", { **_who(info), "participant_id": info.get("participant_id"), "released_locks": info.get("released_locks", []), "users": users, }, to=room, namespace=ns, )'):
        "the room's people and locks: names, roles and ids",
    ('collaboration/events.py', 'register._join', 'sio.emit( "user_joined", {**user_info, **room_state.numbered(me), "users": snap["users"]}, to=room, skip_sid=request.sid, namespace=ns, )'):
        "the room's people: names, roles and ids",
    ('collaboration/events.py', 'register._node_lock', 'sio.emit( "node_locked", {"nodeId": node_id, "lock": lock}, to=room, namespace=ns, )'):
        "a node's lock: its id and its holder's name",
    ('collaboration/events.py', 'register._node_unlock', 'sio.emit( "node_unlocked", {"nodeId": node_id}, to=room, namespace=ns, )'):
        "a node id only",
    ('collaboration/history.py', '_append_points', 'open(path, "ab+")'):
        "the history's points: ids, authors, labels and code; agents' text only through write, a choke",
    ('collaboration/history.py', '_write_points', 'open(tmp, "wb")'):
        "the history's points: ids, authors, labels and code; agents' text only through write, a choke",
    ('collaboration/history.py', '_tell', 'sio.emit(CHANGED_EVENT, {"projectId": entry.project_id}, to=sid, namespace=COLLAB_NAMESPACE)'):
        "tells the editors' tabs a dataflow id only",
    ('collaboration/owner_calls.py', '<module>', 'Blueprint("owner_calls", __name__)'):
        "answers another backend process of the start over 127.0.0.1, signed; never a person",
    ('collaboration/owner_uses.py', '_write', 'tmp.write_text(json.dumps(body, indent=2), encoding="utf-8")'):
        "writes the dataset and package ids an owner's changes named",
    ('collaboration/roles.py', 'set_user_role', 'sio.emit("node_unlocked", {"nodeId": node_id}, to=room, namespace=COLLAB_NAMESPACE)'):
        "a node id only",
    ('collaboration/roles.py', 'set_user_role', 'sio.emit("roles_changed", {"users": room_state.users_in(room)}, to=room, namespace=COLLAB_NAMESPACE)'):
        "the room's people: names, roles and ids",
    ('collaboration/roles.py', 'tell_editors', 'sio.emit(event, payload, to=sid, namespace=COLLAB_NAMESPACE)'):
        "fed by turn_jobs._publish, a choke, and by PacedWord._say and a run's start, which tell ids only",
    ('collaboration/roles.py', 'PacedWord._say', 'tell_editors(project_id, self.event, payload, app=app)'):
        "tells a dataflow id and the ids of what changed",
    # common/
    ('common/file_locks.py', 'interprocess_lock', 'open(lock_path, "w")'):
        "opens a lock file to lock it; writes no text",
    ('common/file_locks.py', 'interprocess_lock', 'open(lock_path, "a+")'):
        "opens a lock file to lock it, on Windows; writes no text",
    ('common/file_locks.py', 'is_held', 'open(lock_path, "r+b")'):
        "opens a lock file to test it, on Windows; writes no text",
    ('common/file_locks.py', '_turnstile', 'open(_turnstile_of(lock_path), "ab")'):
        "opens a lock's turnstile to lock it, made where it is missing; writes no text",
    ('common/file_locks.py', '_interprocess_lock_if_free', 'open(lock_path, "w")'):
        "opens a lock file to lock it where it is free; writes no text",
    ('common/file_locks.py', '_interprocess_lock_if_free', 'open(lock_path, "a+")'):
        "opens a lock file to lock it where it is free, on Windows; writes no text",
    ('common/file_locks.py', 'exclusive_lock', 'interprocess_lock(lock_path)'):
        "takes the lock file; writes no text",
    ('common/file_locks.py', 'shared_lock', 'interprocess_lock(lock_path, shared=True)'):
        "takes the lock file shared; writes no text",
    ('common/linked_files.py', 'write_whole', 'os.fdopen(fd, "wb")'):
        "a map tile's picture, from a service asked with no key, or a file of a run a server computed",
    ('common/owner_only_file.py', 'locked', 'exclusive_lock(directory / f".{filename}.lock", namespace=namespace, key=key)'):
        "takes an owner-only store's lock file; writes no text",
    ('common/owner_only_file.py', 'write_json', 'os.fdopen(fd, "w", encoding="utf-8")'):
        "writes owner-only stores, the key stores themselves, 0600 for their owner",
    ('common/owner_only_file.py', 'write_json', 'json.dump(doc, handle, indent=2, sort_keys=True)'):
        "writes owner-only stores, the key stores themselves, 0600 for their owner",
    ('common/safe_archive.py', 'copy_member', 'open(dest, "wb")'):
        "unpacks a person's upload, or a source's download through CredentialedTransport.download, a choke",
    ('common/safe_archive.py', 'gunzip', 'open(dest, "wb")'):
        "unpacks a person's upload, or a source's download through CredentialedTransport.download, a choke",
    ('common/shared_budgets.py', '_write', 'part.write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")'):
        "writes budget counts and holders' ids only",
    ('common/shared_budgets.py', 'State.held', 'exclusive_lock(folder / "state.lock", namespace="budget-state", key=self.name)'):
        "takes a budget's lock file; writes no text",
    ('common/shared_budgets.py', 'State.clear', 'exclusive_lock(folder / "state.lock", namespace="budget-state", key=self.name)'):
        "takes a budget's lock file; writes no text",
    ('common/shared_budgets.py', 'Places.take', 'interprocess_lock(folder / f"{key}.lock")'):
        "takes a budget's lock file; writes no text",
    ('common/shared_budgets.py', 'Places._held', 'exclusive_lock(folder / "places.lock", namespace="budget-places", key=self.name)'):
        "takes a budget's lock file; writes no text",
    ('common/signed_links.py', 'link_secret', 'os.fdopen(fd, "wb")'):
        "random bytes, this deployment's own link key",
}
