../run-spec-agent-test
├── AGENTS.md
├── Makefile
├── PLAN.md
├── README.md
├── local_pm_workdirs
│   └── default
├── pyproject.toml
├── server
│   ├── __init__.py
│   ├── mcp
│   │   ├── __init__.py
│   │   └── task_registry.py
│   ├── task_registry.py
│   └── task_registry_stream.py
├── src
│   ├── hello_world
│   │   ├── __init__.py
│   │   ├── __main__.py
│   │   ├── app.py
│   │   └── cli.py
│   └── run_spec_fixture
│       ├── __init__.py
│       ├── __pycache__
│       │   ├── __init__.cpython-313.pyc
│       │   └── fixture.cpython-313.pyc
│       └── fixture.py
├── tasks
│   └── todo.md
├── tests
│   ├── __pycache__
│   │   └── test_task_registry_mcp.cpython-313-pytest-8.3.5.pyc
│   ├── test_app.py
│   └── test_task_registry_mcp.py
└── var
    ├── data.db
    └── logs
        └── task_registry_mcp.log

14 directories, 24 files


---


.
├── AGENT-MCP-TOOLS.md
├── AGENTS.md
├── BUG.md
├── CHANGELOG.md
├── CODEX-APPROVALS.md
├── CODEX-V0.60.1-NODE-ADAPTER.md
├── CODEX-V0.60.1.md
├── CONCEPT.md
├── CONTRIBUTING.md
├── FEAT.md
├── GOLDEN-EXEC.md
├── Makefile
├── PM-ITR-LOOP.md
├── PM-OPTIONS-NEXT.md
├── PUB-SUB.md
├── Pasted image.png
├── README.md
├── RUNSPEC-CLI-TEST.md
├── TEST-COVERAGE.md
├── agents
│   └── transcripts
├── codex-adapter
│   ├── README.md
│   ├── package-lock.json
│   ├── package.json
│   └── src
│       └── index.js
├── config
│   ├── codex_pm_config.toml
│   └── repos.json
├── core_dev_pm_chat_htmx.egg-info
│   ├── PKG-INFO
│   ├── SOURCES.txt
│   ├── dependency_links.txt
│   ├── requires.txt
│   └── top_level.txt
├── dev.sh
├── infra
│   ├── DEPLOYMENT.md
│   └── docker-compose.yml
├── local_pm_workdirs
│   ├── config.toml
│   └── default
│       ├── repos
│       │   ├── core-dev-pm-chat-htmx -> /home/m4xx3d0ut/git/core-dev-pm-chat-htmx
│       │   └── run-spec-agent-test -> /home/m4xx3d0ut/git/run-spec-agent-test
│       └── review
│           ├── task:1
│           │   ├── Makefile
│           │   ├── PLAN.md
│           │   ├── README.md
│           │   ├── pyproject.toml
│           │   ├── src
│           │   │   └── hello_world
│           │   │       ├── __init__.py
│           │   │       ├── __main__.py
│           │   │       ├── app.py
│           │   │       └── cli.py
│           │   ├── tasks
│           │   │   └── todo.md
│           │   └── tests
│           │       └── test_app.py
│           ├── task:2
│           │   ├── README.md
│           │   └── tasks
│           │       └── todo.md
│           └── task:3
│               ├── README.md
│               ├── src
│               │   └── run_spec_fixture
│               │       ├── __init__.py
│               │       └── fixture.py
│               └── tests
│                   └── test_task_registry_mcp.py
├── pyproject.toml
├── pytest.ini
├── server
│   ├── __init__.py
│   ├── app.py
│   ├── broker.py
│   ├── codex_auth.py
│   ├── codex_cli.py
│   ├── codex_client.py
│   ├── codex_mcp.py
│   ├── codex_sdk.py
│   ├── db.py
│   ├── fs.py
│   ├── mcp
│   │   ├── __init__.py
│   │   └── task_registry.py
│   ├── pm_agent.py
│   ├── pm_orchestrator.py
│   ├── providers.py
│   ├── run_spec_parser.py
│   ├── security.py
│   ├── task_registry.py
│   ├── task_registry_stream.py
│   └── workspaces.py
├── sessions
│   └── 2025
│       └── 11
│           └── 20
│               ├── rollout-2025-11-20T10-09-58-019aa275-75b5-77f2-bd80-2cbd4ef27301.jsonl
│               ├── rollout-2025-11-20T10-09-58-019aa275-75bf-7702-b91e-a3d080043867.jsonl
│               ├── rollout-2025-11-20T10-11-50-019aa277-2ae5-7ed2-a1f6-732e48e6c8d6.jsonl
│               ├── rollout-2025-11-20T12-02-57-019aa2dc-e69f-7633-ab2f-56ee0e7c44b4.jsonl
│               ├── rollout-2025-11-20T13-35-09-019aa331-5233-7c91-9264-f18eb283defb.jsonl
│               ├── rollout-2025-11-20T13-38-30-019aa334-61ef-7a20-a6dd-325f577a80b0.jsonl
│               ├── rollout-2025-11-20T16-22-36-019aa3ca-9eec-7ea1-b2a9-0410208c29c9.jsonl
│               └── rollout-2025-11-20T16-42-08-019aa3dc-7fdb-7950-87ad-b8436c636216.jsonl
├── src
│   └── codex
│       ├── AGENTS.md
│       ├── CHANGELOG.md
│       ├── LICENSE
│       ├── NOTICE
│       ├── PNPM.md
│       ├── README.md
│       ├── cliff.toml
│       ├── codex-cli
│       │   ├── Dockerfile
│       │   ├── README.md
│       │   ├── bin
│       │   │   ├── codex.js
│       │   │   └── rg
│       │   ├── package-lock.json
│       │   ├── package.json
│       │   └── scripts
│       │       ├── README.md
│       │       ├── build_container.sh
│       │       ├── build_npm_package.py
│       │       ├── init_firewall.sh
│       │       ├── install_native_deps.py
│       │       └── run_in_container.sh
│       ├── codex-rs
│       │   ├── Cargo.lock
│       │   ├── Cargo.toml
│       │   ├── README.md
│       │   ├── ansi-escape
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── app-server
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── src
│       │   │   │   ├── bespoke_event_handling.rs
│       │   │   │   ├── codex_message_processor.rs
│       │   │   │   ├── error_code.rs
│       │   │   │   ├── fuzzy_file_search.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── message_processor.rs
│       │   │   │   ├── models.rs
│       │   │   │   └── outgoing_message.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── common
│       │   │       │   ├── Cargo.toml
│       │   │       │   ├── auth_fixtures.rs
│       │   │       │   ├── lib.rs
│       │   │       │   ├── mcp_process.rs
│       │   │       │   ├── mock_model_server.rs
│       │   │       │   ├── responses.rs
│       │   │       │   └── rollout.rs
│       │   │       └── suite
│       │   │           ├── archive_conversation.rs
│       │   │           ├── auth.rs
│       │   │           ├── codex_message_processor_flow.rs
│       │   │           ├── config.rs
│       │   │           ├── create_conversation.rs
│       │   │           ├── fuzzy_file_search.rs
│       │   │           ├── interrupt.rs
│       │   │           ├── list_resume.rs
│       │   │           ├── login.rs
│       │   │           ├── mod.rs
│       │   │           ├── send_message.rs
│       │   │           ├── set_default_model.rs
│       │   │           ├── user_agent.rs
│       │   │           ├── user_info.rs
│       │   │           └── v2
│       │   │               ├── account.rs
│       │   │               ├── mod.rs
│       │   │               ├── model_list.rs
│       │   │               ├── rate_limits.rs
│       │   │               ├── review.rs
│       │   │               ├── thread_archive.rs
│       │   │               ├── thread_list.rs
│       │   │               ├── thread_resume.rs
│       │   │               ├── thread_start.rs
│       │   │               ├── turn_interrupt.rs
│       │   │               └── turn_start.rs
│       │   ├── app-server-protocol
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── bin
│       │   │       │   └── export.rs
│       │   │       ├── export.rs
│       │   │       ├── jsonrpc_lite.rs
│       │   │       ├── lib.rs
│       │   │       └── protocol
│       │   │           ├── common.rs
│       │   │           ├── mod.rs
│       │   │           ├── thread_history.rs
│       │   │           ├── v1.rs
│       │   │           └── v2.rs
│       │   ├── app-server-test-client
│       │   │   ├── Cargo.lock
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       └── main.rs
│       │   ├── apply-patch
│       │   │   ├── Cargo.toml
│       │   │   ├── apply_patch_tool_instructions.md
│       │   │   ├── src
│       │   │   │   ├── lib.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── parser.rs
│       │   │   │   ├── seek_sequence.rs
│       │   │   │   └── standalone_executable.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       └── suite
│       │   │           ├── cli.rs
│       │   │           ├── mod.rs
│       │   │           └── tool.rs
│       │   ├── arg0
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── async-utils
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── backend-client
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── client.rs
│       │   │   │   ├── lib.rs
│       │   │   │   └── types.rs
│       │   │   └── tests
│       │   │       └── fixtures
│       │   │           ├── task_details_with_diff.json
│       │   │           └── task_details_with_error.json
│       │   ├── chatgpt
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── src
│       │   │   │   ├── apply_command.rs
│       │   │   │   ├── chatgpt_client.rs
│       │   │   │   ├── chatgpt_token.rs
│       │   │   │   ├── get_task.rs
│       │   │   │   └── lib.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── suite
│       │   │       │   ├── apply_command_e2e.rs
│       │   │       │   └── mod.rs
│       │   │       └── task_turn_fixture.json
│       │   ├── cli
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── debug_sandbox
│       │   │   │   │   ├── pid_tracker.rs
│       │   │   │   │   └── seatbelt.rs
│       │   │   │   ├── debug_sandbox.rs
│       │   │   │   ├── exit_status.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── login.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── mcp_cmd.rs
│       │   │   │   └── wsl_paths.rs
│       │   │   └── tests
│       │   │       ├── mcp_add_remove.rs
│       │   │       └── mcp_list.rs
│       │   ├── clippy.toml
│       │   ├── cloud-tasks
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── app.rs
│       │   │   │   ├── cli.rs
│       │   │   │   ├── env_detect.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── new_task.rs
│       │   │   │   ├── scrollable_diff.rs
│       │   │   │   ├── ui.rs
│       │   │   │   └── util.rs
│       │   │   └── tests
│       │   │       └── env_filter.rs
│       │   ├── cloud-tasks-client
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── api.rs
│       │   │       ├── http.rs
│       │   │       ├── lib.rs
│       │   │       └── mock.rs
│       │   ├── code
│       │   ├── codex-backend-openapi-models
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── lib.rs
│       │   │       └── models
│       │   │           ├── code_task_details_response.rs
│       │   │           ├── credit_status_details.rs
│       │   │           ├── external_pull_request_response.rs
│       │   │           ├── git_pull_request.rs
│       │   │           ├── mod.rs
│       │   │           ├── paginated_list_task_list_item_.rs
│       │   │           ├── rate_limit_status_details.rs
│       │   │           ├── rate_limit_status_payload.rs
│       │   │           ├── rate_limit_window_snapshot.rs
│       │   │           ├── task_list_item.rs
│       │   │           └── task_response.rs
│       │   ├── common
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       ├── approval_mode_cli_arg.rs
│       │   │       ├── approval_presets.rs
│       │   │       ├── config_override.rs
│       │   │       ├── config_summary.rs
│       │   │       ├── elapsed.rs
│       │   │       ├── format_env_display.rs
│       │   │       ├── fuzzy_match.rs
│       │   │       ├── lib.rs
│       │   │       ├── model_presets.rs
│       │   │       ├── oss.rs
│       │   │       ├── sandbox_mode_cli_arg.rs
│       │   │       └── sandbox_summary.rs
│       │   ├── config.md
│       │   ├── core
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── gpt-5.1-codex-max_prompt.md
│       │   │   ├── gpt_5_1_prompt.md
│       │   │   ├── gpt_5_codex_prompt.md
│       │   │   ├── prompt.md
│       │   │   ├── review_prompt.md
│       │   │   ├── src
│       │   │   │   ├── apply_patch.rs
│       │   │   │   ├── auth
│       │   │   │   │   └── storage.rs
│       │   │   │   ├── auth.rs
│       │   │   │   ├── bash.rs
│       │   │   │   ├── chat_completions.rs
│       │   │   │   ├── client.rs
│       │   │   │   ├── client_common.rs
│       │   │   │   ├── codex.rs
│       │   │   │   ├── codex_conversation.rs
│       │   │   │   ├── codex_delegate.rs
│       │   │   │   ├── command_safety
│       │   │   │   │   ├── is_dangerous_command.rs
│       │   │   │   │   ├── is_safe_command.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   └── windows_safe_commands.rs
│       │   │   │   ├── compact.rs
│       │   │   │   ├── compact_remote.rs
│       │   │   │   ├── config
│       │   │   │   │   ├── edit.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── profile.rs
│       │   │   │   │   └── types.rs
│       │   │   │   ├── config_loader
│       │   │   │   │   ├── macos.rs
│       │   │   │   │   └── mod.rs
│       │   │   │   ├── context_manager
│       │   │   │   │   ├── history.rs
│       │   │   │   │   ├── history_tests.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   └── normalize.rs
│       │   │   │   ├── conversation_manager.rs
│       │   │   │   ├── custom_prompts.rs
│       │   │   │   ├── default_client.rs
│       │   │   │   ├── environment_context.rs
│       │   │   │   ├── error.rs
│       │   │   │   ├── event_mapping.rs
│       │   │   │   ├── exec.rs
│       │   │   │   ├── exec_env.rs
│       │   │   │   ├── features
│       │   │   │   │   └── legacy.rs
│       │   │   │   ├── features.rs
│       │   │   │   ├── flags.rs
│       │   │   │   ├── function_tool.rs
│       │   │   │   ├── git_info.rs
│       │   │   │   ├── landlock.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── mcp
│       │   │   │   │   ├── auth.rs
│       │   │   │   │   └── mod.rs
│       │   │   │   ├── mcp_connection_manager.rs
│       │   │   │   ├── mcp_tool_call.rs
│       │   │   │   ├── message_history.rs
│       │   │   │   ├── model_family.rs
│       │   │   │   ├── model_provider_info.rs
│       │   │   │   ├── openai_model_info.rs
│       │   │   │   ├── otel_init.rs
│       │   │   │   ├── parse_command.rs
│       │   │   │   ├── powershell.rs
│       │   │   │   ├── project_doc.rs
│       │   │   │   ├── response_processing.rs
│       │   │   │   ├── review_format.rs
│       │   │   │   ├── rollout
│       │   │   │   │   ├── list.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── policy.rs
│       │   │   │   │   ├── recorder.rs
│       │   │   │   │   └── tests.rs
│       │   │   │   ├── safety.rs
│       │   │   │   ├── sandboxing
│       │   │   │   │   ├── assessment.rs
│       │   │   │   │   └── mod.rs
│       │   │   │   ├── seatbelt.rs
│       │   │   │   ├── seatbelt_base_policy.sbpl
│       │   │   │   ├── seatbelt_network_policy.sbpl
│       │   │   │   ├── shell.rs
│       │   │   │   ├── spawn.rs
│       │   │   │   ├── state
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── service.rs
│       │   │   │   │   ├── session.rs
│       │   │   │   │   └── turn.rs
│       │   │   │   ├── tasks
│       │   │   │   │   ├── compact.rs
│       │   │   │   │   ├── ghost_snapshot.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── regular.rs
│       │   │   │   │   ├── review.rs
│       │   │   │   │   ├── undo.rs
│       │   │   │   │   └── user_shell.rs
│       │   │   │   ├── terminal.rs
│       │   │   │   ├── token_data.rs
│       │   │   │   ├── tools
│       │   │   │   │   ├── context.rs
│       │   │   │   │   ├── events.rs
│       │   │   │   │   ├── handlers
│       │   │   │   │   │   ├── apply_patch.rs
│       │   │   │   │   │   ├── grep_files.rs
│       │   │   │   │   │   ├── list_dir.rs
│       │   │   │   │   │   ├── mcp.rs
│       │   │   │   │   │   ├── mcp_resource.rs
│       │   │   │   │   │   ├── mod.rs
│       │   │   │   │   │   ├── plan.rs
│       │   │   │   │   │   ├── read_file.rs
│       │   │   │   │   │   ├── shell.rs
│       │   │   │   │   │   ├── test_sync.rs
│       │   │   │   │   │   ├── tool_apply_patch.lark
│       │   │   │   │   │   ├── unified_exec.rs
│       │   │   │   │   │   └── view_image.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── orchestrator.rs
│       │   │   │   │   ├── parallel.rs
│       │   │   │   │   ├── registry.rs
│       │   │   │   │   ├── router.rs
│       │   │   │   │   ├── runtimes
│       │   │   │   │   │   ├── apply_patch.rs
│       │   │   │   │   │   ├── mod.rs
│       │   │   │   │   │   ├── shell.rs
│       │   │   │   │   │   └── unified_exec.rs
│       │   │   │   │   ├── sandboxing.rs
│       │   │   │   │   └── spec.rs
│       │   │   │   ├── truncate.rs
│       │   │   │   ├── turn_diff_tracker.rs
│       │   │   │   ├── unified_exec
│       │   │   │   │   ├── errors.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── session.rs
│       │   │   │   │   └── session_manager.rs
│       │   │   │   ├── user_instructions.rs
│       │   │   │   ├── user_notification.rs
│       │   │   │   ├── user_shell_command.rs
│       │   │   │   └── util.rs
│       │   │   ├── templates
│       │   │   │   ├── compact
│       │   │   │   │   ├── prompt.md
│       │   │   │   │   └── summary_prefix.md
│       │   │   │   ├── parallel
│       │   │   │   │   └── instructions.md
│       │   │   │   ├── review
│       │   │   │   │   ├── exit_interrupted.xml
│       │   │   │   │   ├── exit_success.xml
│       │   │   │   │   ├── history_message_completed.md
│       │   │   │   │   └── history_message_interrupted.md
│       │   │   │   └── sandboxing
│       │   │   │       └── assessment_prompt.md
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── chat_completions_payload.rs
│       │   │       ├── chat_completions_sse.rs
│       │   │       ├── cli_responses_fixture.sse
│       │   │       ├── common
│       │   │       │   ├── Cargo.toml
│       │   │       │   ├── lib.rs
│       │   │       │   ├── responses.rs
│       │   │       │   ├── test_codex.rs
│       │   │       │   └── test_codex_exec.rs
│       │   │       ├── fixtures
│       │   │       │   ├── completed_template.json
│       │   │       │   └── incomplete_sse.json
│       │   │       ├── responses_headers.rs
│       │   │       └── suite
│       │   │           ├── abort_tasks.rs
│       │   │           ├── apply_patch_cli.rs
│       │   │           ├── approvals.rs
│       │   │           ├── auth_refresh.rs
│       │   │           ├── cli_stream.rs
│       │   │           ├── client.rs
│       │   │           ├── codex_delegate.rs
│       │   │           ├── compact.rs
│       │   │           ├── compact_remote.rs
│       │   │           ├── compact_resume_fork.rs
│       │   │           ├── deprecation_notice.rs
│       │   │           ├── exec.rs
│       │   │           ├── fork_conversation.rs
│       │   │           ├── grep_files.rs
│       │   │           ├── items.rs
│       │   │           ├── json_result.rs
│       │   │           ├── list_dir.rs
│       │   │           ├── live_cli.rs
│       │   │           ├── mod.rs
│       │   │           ├── model_overrides.rs
│       │   │           ├── model_tools.rs
│       │   │           ├── otel.rs
│       │   │           ├── prompt_caching.rs
│       │   │           ├── quota_exceeded.rs
│       │   │           ├── read_file.rs
│       │   │           ├── resume.rs
│       │   │           ├── resume_warning.rs
│       │   │           ├── review.rs
│       │   │           ├── rmcp_client.rs
│       │   │           ├── rollout_list_find.rs
│       │   │           ├── seatbelt.rs
│       │   │           ├── shell_serialization.rs
│       │   │           ├── stream_error_allows_next_turn.rs
│       │   │           ├── stream_no_completed.rs
│       │   │           ├── tool_harness.rs
│       │   │           ├── tool_parallelism.rs
│       │   │           ├── tools.rs
│       │   │           ├── truncation.rs
│       │   │           ├── undo.rs
│       │   │           ├── unified_exec.rs
│       │   │           ├── user_notification.rs
│       │   │           ├── user_shell_cmd.rs
│       │   │           └── view_image.rs
│       │   ├── default.nix
│       │   ├── docs
│       │   │   ├── codex_mcp_interface.md
│       │   │   └── protocol_v1.md
│       │   ├── exec
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── cli.rs
│       │   │   │   ├── event_processor.rs
│       │   │   │   ├── event_processor_with_human_output.rs
│       │   │   │   ├── event_processor_with_jsonl_output.rs
│       │   │   │   ├── exec_events.rs
│       │   │   │   ├── lib.rs
│       │   │   │   └── main.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── event_processor_with_json_output.rs
│       │   │       ├── fixtures
│       │   │       │   ├── apply_patch_freeform_final.txt
│       │   │       │   └── cli_responses_fixture.sse
│       │   │       └── suite
│       │   │           ├── add_dir.rs
│       │   │           ├── apply_patch.rs
│       │   │           ├── auth_env.rs
│       │   │           ├── mod.rs
│       │   │           ├── originator.rs
│       │   │           ├── output_schema.rs
│       │   │           ├── resume.rs
│       │   │           ├── sandbox.rs
│       │   │           └── server_error_exit.rs
│       │   ├── exec-server
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── main.rs
│       │   │       ├── posix
│       │   │       │   ├── escalate_client.rs
│       │   │       │   ├── escalate_protocol.rs
│       │   │       │   ├── escalate_server.rs
│       │   │       │   ├── mcp.rs
│       │   │       │   └── socket.rs
│       │   │       └── posix.rs
│       │   ├── execpolicy
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── build.rs
│       │   │   ├── src
│       │   │   │   ├── arg_matcher.rs
│       │   │   │   ├── arg_resolver.rs
│       │   │   │   ├── arg_type.rs
│       │   │   │   ├── default.policy
│       │   │   │   ├── error.rs
│       │   │   │   ├── exec_call.rs
│       │   │   │   ├── execv_checker.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── opt.rs
│       │   │   │   ├── policy.rs
│       │   │   │   ├── policy_parser.rs
│       │   │   │   ├── program.rs
│       │   │   │   ├── sed_command.rs
│       │   │   │   └── valid_exec.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       └── suite
│       │   │           ├── bad.rs
│       │   │           ├── cp.rs
│       │   │           ├── good.rs
│       │   │           ├── head.rs
│       │   │           ├── literal.rs
│       │   │           ├── ls.rs
│       │   │           ├── mod.rs
│       │   │           ├── parse_sed_command.rs
│       │   │           ├── pwd.rs
│       │   │           └── sed.rs
│       │   ├── execpolicy2
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── examples
│       │   │   │   └── example.codexpolicy
│       │   │   ├── src
│       │   │   │   ├── decision.rs
│       │   │   │   ├── error.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── parser.rs
│       │   │   │   ├── policy.rs
│       │   │   │   └── rule.rs
│       │   │   └── tests
│       │   │       └── basic.rs
│       │   ├── feedback
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── file-search
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       ├── cli.rs
│       │   │       ├── lib.rs
│       │   │       └── main.rs
│       │   ├── justfile
│       │   ├── keyring-store
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── linux-sandbox
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── src
│       │   │   │   ├── landlock.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── linux_run_main.rs
│       │   │   │   └── main.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       └── suite
│       │   │           ├── landlock.rs
│       │   │           └── mod.rs
│       │   ├── lmstudio
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── client.rs
│       │   │       └── lib.rs
│       │   ├── login
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── assets
│       │   │   │   │   └── success.html
│       │   │   │   ├── device_code_auth.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── pkce.rs
│       │   │   │   └── server.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       └── suite
│       │   │           ├── device_code_login.rs
│       │   │           ├── login_server_e2e.rs
│       │   │           └── mod.rs
│       │   ├── mcp-server
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── codex_tool_config.rs
│       │   │   │   ├── codex_tool_runner.rs
│       │   │   │   ├── error_code.rs
│       │   │   │   ├── exec_approval.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── message_processor.rs
│       │   │   │   ├── outgoing_message.rs
│       │   │   │   ├── patch_approval.rs
│       │   │   │   └── tool_handlers
│       │   │   │       └── mod.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── common
│       │   │       │   ├── Cargo.toml
│       │   │       │   ├── lib.rs
│       │   │       │   ├── mcp_process.rs
│       │   │       │   ├── mock_model_server.rs
│       │   │       │   └── responses.rs
│       │   │       └── suite
│       │   │           ├── codex_tool.rs
│       │   │           └── mod.rs
│       │   ├── mcp-types
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── check_lib_rs.py
│       │   │   ├── generate_mcp_types.py
│       │   │   ├── schema
│       │   │   │   ├── 2025-03-26
│       │   │   │   │   └── schema.json
│       │   │   │   └── 2025-06-18
│       │   │   │       └── schema.json
│       │   │   ├── src
│       │   │   │   └── lib.rs
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       └── suite
│       │   │           ├── initialize.rs
│       │   │           ├── mod.rs
│       │   │           └── progress_notification.rs
│       │   ├── ollama
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── client.rs
│       │   │       ├── lib.rs
│       │   │       ├── parser.rs
│       │   │       ├── pull.rs
│       │   │       └── url.rs
│       │   ├── otel
│       │   │   ├── Cargo.toml
│       │   │   └── src
│       │   │       ├── config.rs
│       │   │       ├── lib.rs
│       │   │       ├── otel_event_manager.rs
│       │   │       └── otel_provider.rs
│       │   ├── process-hardening
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       └── lib.rs
│       │   ├── protocol
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   └── src
│       │   │       ├── account.rs
│       │   │       ├── approvals.rs
│       │   │       ├── config_types.rs
│       │   │       ├── conversation_id.rs
│       │   │       ├── custom_prompts.rs
│       │   │       ├── items.rs
│       │   │       ├── lib.rs
│       │   │       ├── message_history.rs
│       │   │       ├── models.rs
│       │   │       ├── num_format.rs
│       │   │       ├── parse_command.rs
│       │   │       ├── plan_tool.rs
│       │   │       ├── protocol.rs
│       │   │       └── user_input.rs
│       │   ├── responses-api-proxy
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── npm
│       │   │   │   ├── README.md
│       │   │   │   ├── bin
│       │   │   │   │   └── codex-responses-api-proxy.js
│       │   │   │   └── package.json
│       │   │   └── src
│       │   │       ├── lib.rs
│       │   │       ├── main.rs
│       │   │       └── read_api_key.rs
│       │   ├── rmcp-client
│       │   │   ├── Cargo.toml
│       │   │   ├── src
│       │   │   │   ├── auth_status.rs
│       │   │   │   ├── bin
│       │   │   │   │   ├── rmcp_test_server.rs
│       │   │   │   │   ├── test_stdio_server.rs
│       │   │   │   │   └── test_streamable_http_server.rs
│       │   │   │   ├── find_codex_home.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── logging_client_handler.rs
│       │   │   │   ├── oauth.rs
│       │   │   │   ├── perform_oauth_login.rs
│       │   │   │   ├── program_resolver.rs
│       │   │   │   ├── rmcp_client.rs
│       │   │   │   └── utils.rs
│       │   │   └── tests
│       │   │       └── resources.rs
│       │   ├── rust-toolchain.toml
│       │   ├── rustfmt.toml
│       │   ├── scripts
│       │   │   ├── create_github_release
│       │   │   └── setup-windows.ps1
│       │   ├── stdio-to-uds
│       │   │   ├── Cargo.toml
│       │   │   ├── README.md
│       │   │   ├── src
│       │   │   │   ├── lib.rs
│       │   │   │   └── main.rs
│       │   │   └── tests
│       │   │       └── stdio_to_uds.rs
│       │   ├── tui
│       │   │   ├── Cargo.toml
│       │   │   ├── frames
│       │   │   │   ├── blocks
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── codex
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── default
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── dots
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── hash
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── hbars
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── openai
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── shapes
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   ├── slug
│       │   │   │   │   ├── frame_1.txt
│       │   │   │   │   ├── frame_10.txt
│       │   │   │   │   ├── frame_11.txt
│       │   │   │   │   ├── frame_12.txt
│       │   │   │   │   ├── frame_13.txt
│       │   │   │   │   ├── frame_14.txt
│       │   │   │   │   ├── frame_15.txt
│       │   │   │   │   ├── frame_16.txt
│       │   │   │   │   ├── frame_17.txt
│       │   │   │   │   ├── frame_18.txt
│       │   │   │   │   ├── frame_19.txt
│       │   │   │   │   ├── frame_2.txt
│       │   │   │   │   ├── frame_20.txt
│       │   │   │   │   ├── frame_21.txt
│       │   │   │   │   ├── frame_22.txt
│       │   │   │   │   ├── frame_23.txt
│       │   │   │   │   ├── frame_24.txt
│       │   │   │   │   ├── frame_25.txt
│       │   │   │   │   ├── frame_26.txt
│       │   │   │   │   ├── frame_27.txt
│       │   │   │   │   ├── frame_28.txt
│       │   │   │   │   ├── frame_29.txt
│       │   │   │   │   ├── frame_3.txt
│       │   │   │   │   ├── frame_30.txt
│       │   │   │   │   ├── frame_31.txt
│       │   │   │   │   ├── frame_32.txt
│       │   │   │   │   ├── frame_33.txt
│       │   │   │   │   ├── frame_34.txt
│       │   │   │   │   ├── frame_35.txt
│       │   │   │   │   ├── frame_36.txt
│       │   │   │   │   ├── frame_4.txt
│       │   │   │   │   ├── frame_5.txt
│       │   │   │   │   ├── frame_6.txt
│       │   │   │   │   ├── frame_7.txt
│       │   │   │   │   ├── frame_8.txt
│       │   │   │   │   └── frame_9.txt
│       │   │   │   └── vbars
│       │   │   │       ├── frame_1.txt
│       │   │   │       ├── frame_10.txt
│       │   │   │       ├── frame_11.txt
│       │   │   │       ├── frame_12.txt
│       │   │   │       ├── frame_13.txt
│       │   │   │       ├── frame_14.txt
│       │   │   │       ├── frame_15.txt
│       │   │   │       ├── frame_16.txt
│       │   │   │       ├── frame_17.txt
│       │   │   │       ├── frame_18.txt
│       │   │   │       ├── frame_19.txt
│       │   │   │       ├── frame_2.txt
│       │   │   │       ├── frame_20.txt
│       │   │   │       ├── frame_21.txt
│       │   │   │       ├── frame_22.txt
│       │   │   │       ├── frame_23.txt
│       │   │   │       ├── frame_24.txt
│       │   │   │       ├── frame_25.txt
│       │   │   │       ├── frame_26.txt
│       │   │   │       ├── frame_27.txt
│       │   │   │       ├── frame_28.txt
│       │   │   │       ├── frame_29.txt
│       │   │   │       ├── frame_3.txt
│       │   │   │       ├── frame_30.txt
│       │   │   │       ├── frame_31.txt
│       │   │   │       ├── frame_32.txt
│       │   │   │       ├── frame_33.txt
│       │   │   │       ├── frame_34.txt
│       │   │   │       ├── frame_35.txt
│       │   │   │       ├── frame_36.txt
│       │   │   │       ├── frame_4.txt
│       │   │   │       ├── frame_5.txt
│       │   │   │       ├── frame_6.txt
│       │   │   │       ├── frame_7.txt
│       │   │   │       ├── frame_8.txt
│       │   │   │       └── frame_9.txt
│       │   │   ├── prompt_for_init_command.md
│       │   │   ├── src
│       │   │   │   ├── additional_dirs.rs
│       │   │   │   ├── app.rs
│       │   │   │   ├── app_backtrack.rs
│       │   │   │   ├── app_event.rs
│       │   │   │   ├── app_event_sender.rs
│       │   │   │   ├── ascii_animation.rs
│       │   │   │   ├── bin
│       │   │   │   │   └── md-events.rs
│       │   │   │   ├── bottom_pane
│       │   │   │   │   ├── approval_overlay.rs
│       │   │   │   │   ├── bottom_pane_view.rs
│       │   │   │   │   ├── chat_composer.rs
│       │   │   │   │   ├── chat_composer_history.rs
│       │   │   │   │   ├── command_popup.rs
│       │   │   │   │   ├── custom_prompt_view.rs
│       │   │   │   │   ├── feedback_view.rs
│       │   │   │   │   ├── file_search_popup.rs
│       │   │   │   │   ├── footer.rs
│       │   │   │   │   ├── list_selection_view.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── paste_burst.rs
│       │   │   │   │   ├── popup_consts.rs
│       │   │   │   │   ├── prompt_args.rs
│       │   │   │   │   ├── queued_user_messages.rs
│       │   │   │   │   ├── scroll_state.rs
│       │   │   │   │   ├── selection_popup_common.rs
│       │   │   │   │   ├── snapshots
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__backspace_after_pastes.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__empty.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_ctrl_c_interrupt.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_ctrl_c_quit.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_ctrl_c_then_esc_hint.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_esc_hint_backtrack.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_esc_hint_from_overlay.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_hidden_while_typing.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_overlay_then_external_esc_hint.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__footer_mode_shortcut_overlay.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__large.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__multiple_pastes.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__slash_popup_mo.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__chat_composer__tests__small.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__feedback_view__tests__feedback_view_bad_result.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__feedback_view__tests__feedback_view_bug.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__feedback_view__tests__feedback_view_good_result.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__feedback_view__tests__feedback_view_other.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__feedback_view__tests__feedback_view_render.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_ctrl_c_quit_idle.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_ctrl_c_quit_running.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_esc_hint_idle.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_esc_hint_primed.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_shortcuts_context_running.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_shortcuts_default.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__footer__tests__footer_shortcuts_shift_and_esc.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__list_selection_view__tests__list_selection_model_picker_width_80.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__list_selection_view__tests__list_selection_narrow_width_preserves_rows.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__list_selection_view__tests__list_selection_spacing_with_subtitle.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__list_selection_view__tests__list_selection_spacing_without_subtitle.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__message_queue__tests__render_many_line_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__message_queue__tests__render_one_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__message_queue__tests__render_two_messages.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__message_queue__tests__render_wrapped_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__queued_user_messages__tests__render_many_line_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__queued_user_messages__tests__render_more_than_three_messages.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__queued_user_messages__tests__render_one_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__queued_user_messages__tests__render_two_messages.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__queued_user_messages__tests__render_wrapped_message.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__tests__queued_messages_visible_when_status_hidden_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__tests__status_and_composer_fill_height_without_bottom_padding.snap
│       │   │   │   │   │   ├── codex_tui__bottom_pane__tests__status_and_queued_messages_snapshot.snap
│       │   │   │   │   │   └── codex_tui__bottom_pane__tests__status_hidden_when_height_too_small_height_1.snap
│       │   │   │   │   └── textarea.rs
│       │   │   │   ├── chatwidget
│       │   │   │   │   ├── agent.rs
│       │   │   │   │   ├── interrupts.rs
│       │   │   │   │   ├── session_header.rs
│       │   │   │   │   ├── snapshots
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__apply_patch_manual_flow_history_approved.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__approval_modal_exec.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__approval_modal_exec_no_reason.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__approval_modal_patch.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__approvals_selection_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__approvals_selection_popup@windows.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__binary_size_ideal_response.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_idle_h1.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_idle_h2.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_idle_h3.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_running_h1.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_running_h2.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chat_small_running_h3.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chatwidget_exec_and_status_layout_vt100_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chatwidget_markdown_code_blocks_vt100_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__chatwidget_tall.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__deltas_then_same_final_message_are_rendered_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__disabled_slash_command_while_task_running_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exec_approval_history_decision_aborted_long.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exec_approval_history_decision_aborted_multiline.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exec_approval_history_decision_approved_short.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exec_approval_modal_exec.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step1_start_ls.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step2_finish_ls.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step3_start_cat_foo.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step4_finish_cat_foo.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step5_finish_sed_range.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__exploring_step6_finish_cat_bar.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__feedback_selection_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__feedback_upload_consent_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__final_reasoning_then_message_without_deltas_are_rendered.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__full_access_confirmation_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__interrupt_exec_marks_failed.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__interrupted_turn_error_message.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__local_image_attachment_history_snapshot.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__model_reasoning_selection_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__model_reasoning_selection_popup_extra_high_warning.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__model_selection_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__rate_limit_switch_prompt_popup.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__status_widget_active.snap
│       │   │   │   │   │   ├── codex_tui__chatwidget__tests__status_widget_and_approval_modal.snap
│       │   │   │   │   │   └── codex_tui__chatwidget__tests__update_popup.snap
│       │   │   │   │   └── tests.rs
│       │   │   │   ├── chatwidget.rs
│       │   │   │   ├── cli.rs
│       │   │   │   ├── clipboard_paste.rs
│       │   │   │   ├── color.rs
│       │   │   │   ├── custom_terminal.rs
│       │   │   │   ├── diff_render.rs
│       │   │   │   ├── exec_cell
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── model.rs
│       │   │   │   │   └── render.rs
│       │   │   │   ├── exec_command.rs
│       │   │   │   ├── file_search.rs
│       │   │   │   ├── frames.rs
│       │   │   │   ├── get_git_diff.rs
│       │   │   │   ├── history_cell.rs
│       │   │   │   ├── insert_history.rs
│       │   │   │   ├── key_hint.rs
│       │   │   │   ├── lib.rs
│       │   │   │   ├── live_wrap.rs
│       │   │   │   ├── main.rs
│       │   │   │   ├── markdown.rs
│       │   │   │   ├── markdown_render.rs
│       │   │   │   ├── markdown_render_tests.rs
│       │   │   │   ├── markdown_stream.rs
│       │   │   │   ├── model_migration.rs
│       │   │   │   ├── onboarding
│       │   │   │   │   ├── auth.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── onboarding_screen.rs
│       │   │   │   │   ├── snapshots
│       │   │   │   │   │   └── codex_tui__onboarding__trust_directory__tests__renders_snapshot_for_git_repo.snap
│       │   │   │   │   ├── trust_directory.rs
│       │   │   │   │   └── welcome.rs
│       │   │   │   ├── oss_selection.rs
│       │   │   │   ├── pager_overlay.rs
│       │   │   │   ├── public_widgets
│       │   │   │   │   ├── composer_input.rs
│       │   │   │   │   └── mod.rs
│       │   │   │   ├── render
│       │   │   │   │   ├── highlight.rs
│       │   │   │   │   ├── line_utils.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   └── renderable.rs
│       │   │   │   ├── resume_picker.rs
│       │   │   │   ├── selection_list.rs
│       │   │   │   ├── session_log.rs
│       │   │   │   ├── shimmer.rs
│       │   │   │   ├── slash_command.rs
│       │   │   │   ├── snapshots
│       │   │   │   │   ├── codex_tui__diff_render__tests__add_details.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_add_block.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_delete_block.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_multiple_files_block.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_block.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_block_line_numbers_three_digits_text.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_block_relativizes_path.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_block_wraps_long_lines.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_block_wraps_long_lines_text.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__apply_update_with_rename_block.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__blank_context_line.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__single_line_replacement_counts.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__update_details_with_rename.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__vertical_ellipsis_between_hunks.snap
│       │   │   │   │   ├── codex_tui__diff_render__tests__wrap_behavior_insert.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__active_mcp_tool_call_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__coalesced_reads_dedupe_names.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__coalesces_reads_across_multiple_calls.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__coalesces_sequential_reads_within_one_call.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__completed_mcp_tool_call_error_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__completed_mcp_tool_call_multiple_outputs_inline_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__completed_mcp_tool_call_multiple_outputs_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__completed_mcp_tool_call_success_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__completed_mcp_tool_call_wrapped_outputs_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__mcp_tools_output_masks_sensitive_values.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__multiline_command_both_lines_wrap_with_correct_prefixes.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__multiline_command_without_wrap_uses_branch_then_eight_spaces.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__multiline_command_wraps_with_extra_indent_on_subsequent_lines.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__plan_update_with_note_and_wrapping_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__plan_update_without_note_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__ran_cell_multiline_with_stderr_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__single_line_command_compact_when_fits.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__single_line_command_wraps_with_four_space_continuation.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__stderr_tail_more_than_five_lines_snapshot.snap
│       │   │   │   │   ├── codex_tui__history_cell__tests__user_history_cell_wraps_and_prefixes_each_line_snapshot.snap
│       │   │   │   │   ├── codex_tui__markdown_render__markdown_render_tests__markdown_render_complex_snapshot.snap
│       │   │   │   │   ├── codex_tui__model_migration__tests__model_migration_prompt.snap
│       │   │   │   │   ├── codex_tui__model_migration__tests__model_migration_prompt_gpt5_codex.snap
│       │   │   │   │   ├── codex_tui__model_migration__tests__model_migration_prompt_gpt5_codex_mini.snap
│       │   │   │   │   ├── codex_tui__model_migration__tests__model_migration_prompt_gpt5_family.snap
│       │   │   │   │   ├── codex_tui__pager_overlay__tests__static_overlay_snapshot_basic.snap
│       │   │   │   │   ├── codex_tui__pager_overlay__tests__static_overlay_wraps_long_lines.snap
│       │   │   │   │   ├── codex_tui__pager_overlay__tests__transcript_overlay_apply_patch_scroll_vt100.snap
│       │   │   │   │   ├── codex_tui__pager_overlay__tests__transcript_overlay_snapshot_basic.snap
│       │   │   │   │   ├── codex_tui__resume_picker__tests__resume_picker_table.snap
│       │   │   │   │   ├── codex_tui__status_indicator_widget__tests__renders_truncated.snap
│       │   │   │   │   ├── codex_tui__status_indicator_widget__tests__renders_with_queued_messages.snap
│       │   │   │   │   ├── codex_tui__status_indicator_widget__tests__renders_with_queued_messages@macos.snap
│       │   │   │   │   ├── codex_tui__status_indicator_widget__tests__renders_with_working_header.snap
│       │   │   │   │   └── codex_tui__update_prompt__tests__update_prompt_modal.snap
│       │   │   │   ├── status
│       │   │   │   │   ├── account.rs
│       │   │   │   │   ├── card.rs
│       │   │   │   │   ├── format.rs
│       │   │   │   │   ├── helpers.rs
│       │   │   │   │   ├── mod.rs
│       │   │   │   │   ├── rate_limits.rs
│       │   │   │   │   ├── snapshots
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_cached_limits_hide_credits_without_flag.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_includes_credits_and_limits.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_includes_monthly_limit.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_includes_reasoning_details.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_shows_empty_limits_message.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_shows_missing_limits_message.snap
│       │   │   │   │   │   ├── codex_tui__status__tests__status_snapshot_shows_stale_limits_message.snap
│       │   │   │   │   │   └── codex_tui__status__tests__status_snapshot_truncates_in_narrow_terminal.snap
│       │   │   │   │   └── tests.rs
│       │   │   │   ├── status_indicator_widget.rs
│       │   │   │   ├── streaming
│       │   │   │   │   ├── controller.rs
│       │   │   │   │   └── mod.rs
│       │   │   │   ├── style.rs
│       │   │   │   ├── terminal_palette.rs
│       │   │   │   ├── test_backend.rs
│       │   │   │   ├── text_formatting.rs
│       │   │   │   ├── tui
│       │   │   │   │   └── job_control.rs
│       │   │   │   ├── tui.rs
│       │   │   │   ├── ui_consts.rs
│       │   │   │   ├── update_action.rs
│       │   │   │   ├── update_prompt.rs
│       │   │   │   ├── updates.rs
│       │   │   │   ├── version.rs
│       │   │   │   └── wrapping.rs
│       │   │   ├── styles.md
│       │   │   └── tests
│       │   │       ├── all.rs
│       │   │       ├── fixtures
│       │   │       │   └── oss-story.jsonl
│       │   │       ├── suite
│       │   │       │   ├── mod.rs
│       │   │       │   ├── status_indicator.rs
│       │   │       │   ├── vt100_history.rs
│       │   │       │   └── vt100_live_commit.rs
│       │   │       └── test_backend.rs
│       │   ├── utils
│       │   │   ├── cache
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       └── lib.rs
│       │   │   ├── git
│       │   │   │   ├── Cargo.toml
│       │   │   │   ├── README.md
│       │   │   │   └── src
│       │   │   │       ├── apply.rs
│       │   │   │       ├── branch.rs
│       │   │   │       ├── errors.rs
│       │   │   │       ├── ghost_commits.rs
│       │   │   │       ├── lib.rs
│       │   │   │       ├── operations.rs
│       │   │   │       └── platform.rs
│       │   │   ├── image
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       ├── error.rs
│       │   │   │       └── lib.rs
│       │   │   ├── json-to-toml
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       └── lib.rs
│       │   │   ├── pty
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       └── lib.rs
│       │   │   ├── readiness
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       └── lib.rs
│       │   │   ├── string
│       │   │   │   ├── Cargo.toml
│       │   │   │   └── src
│       │   │   │       └── lib.rs
│       │   │   └── tokenizer
│       │   │       ├── Cargo.toml
│       │   │       └── src
│       │   │           └── lib.rs
│       │   └── windows-sandbox-rs
│       │       ├── Cargo.lock
│       │       ├── Cargo.toml
│       │       ├── sandbox_smoketests.py
│       │       └── src
│       │           ├── acl.rs
│       │           ├── allow.rs
│       │           ├── audit.rs
│       │           ├── cap.rs
│       │           ├── env.rs
│       │           ├── lib.rs
│       │           ├── logging.rs
│       │           ├── policy.rs
│       │           ├── process.rs
│       │           ├── token.rs
│       │           └── winutil.rs
│       ├── docs
│       │   ├── CLA.md
│       │   ├── advanced.md
│       │   ├── agents_md.md
│       │   ├── authentication.md
│       │   ├── config.md
│       │   ├── contributing.md
│       │   ├── example-config.md
│       │   ├── exec.md
│       │   ├── experimental.md
│       │   ├── faq.md
│       │   ├── getting-started.md
│       │   ├── install.md
│       │   ├── license.md
│       │   ├── open-source-fund.md
│       │   ├── platform-sandboxing.md
│       │   ├── prompts.md
│       │   ├── release_management.md
│       │   ├── sandbox.md
│       │   ├── slash_commands.md
│       │   ├── windows_sandbox_security.md
│       │   └── zdr.md
│       ├── flake.lock
│       ├── flake.nix
│       ├── package.json
│       ├── pnpm-lock.yaml
│       ├── pnpm-workspace.yaml
│       ├── scripts
│       │   ├── asciicheck.py
│       │   ├── debug-codex.sh
│       │   ├── readme_toc.py
│       │   └── stage_npm_packages.py
│       └── sdk
│           └── typescript
│               ├── README.md
│               ├── eslint.config.js
│               ├── jest.config.cjs
│               ├── package.json
│               ├── samples
│               │   ├── basic_streaming.ts
│               │   ├── helpers.ts
│               │   ├── structured_output.ts
│               │   └── structured_output_zod.ts
│               ├── src
│               │   ├── codex.ts
│               │   ├── codexOptions.ts
│               │   ├── events.ts
│               │   ├── exec.ts
│               │   ├── index.ts
│               │   ├── items.ts
│               │   ├── outputSchemaFile.ts
│               │   ├── thread.ts
│               │   ├── threadOptions.ts
│               │   └── turnOptions.ts
│               ├── tests
│               │   ├── abort.test.ts
│               │   ├── codexExecSpy.ts
│               │   ├── responsesProxy.ts
│               │   ├── run.test.ts
│               │   └── runStreamed.test.ts
│               ├── tsconfig.json
│               └── tsup.config.ts
├── style
│   ├── Amazdoomright-o1B0.ttf
│   └── necronomicon_brand_pack
│       ├── AmazDooMLeft.ttf
│       ├── AmazDooMLeft2.ttf
│       ├── AmazDooMLeftOutline.ttf
│       ├── AmazDooMRight.ttf
│       ├── AmazDooMRight2.ttf
│       ├── AmazDooMRightOutline.ttf
│       ├── apple-touch-icon.png
│       ├── favicon-16.png
│       ├── favicon-32.png
│       ├── favicon-48.png
│       ├── head_snippet.html
│       ├── icon_1024.png
│       ├── icon_120.png
│       ├── icon_128.png
│       ├── icon_152.png
│       ├── icon_16.png
│       ├── icon_180.png
│       ├── icon_192.png
│       ├── icon_24.png
│       ├── icon_256.png
│       ├── icon_32.png
│       ├── icon_48.png
│       ├── icon_512.png
│       ├── icon_64.png
│       ├── icon_72.png
│       ├── icon_96.png
│       ├── maskable_icon_192.png
│       ├── maskable_icon_384.png
│       ├── maskable_icon_512.png
│       ├── necronomicon.theme.css
│       ├── necronomicon_glyph_1024.png
│       ├── necronomicon_icon_1024.png
│       ├── opengraph_1200x630.jpg
│       ├── readme_badge.png
│       ├── site.webmanifest
│       └── twitter_1024x512.jpg
├── tasks
│   └── todo.md
├── tests
│   ├── conftest.py
│   ├── server
│   │   ├── test_copy_from_dev.py
│   │   ├── test_display_repo_path.py
│   │   ├── test_init_agents_md.py
│   │   ├── test_repo_choices.py
│   │   └── test_task_registry.py
│   ├── specs
│   │   ├── run_spec_agent.md
│   │   └── run_spec_multi_agent.md
│   ├── test_adapter_badge_and_provider_render.py
│   ├── test_app_enqueue.py
│   ├── test_banner_and_provider.py
│   ├── test_broker.py
│   ├── test_chat.py
│   ├── test_codex_auth.py
│   ├── test_codex_bridge.py
│   ├── test_codex_bridge_patch.py
│   ├── test_codex_client_parse.py
│   ├── test_codex_local_cancel.py
│   ├── test_codex_mcp_config.py
│   ├── test_db_helpers.py
│   ├── test_db_ui_history.py
│   ├── test_files_index.py
│   ├── test_fs_ui.py
│   ├── test_health.py
│   ├── test_history_controls.py
│   ├── test_images_support.py
│   ├── test_login_flow.py
│   ├── test_mcp_connectivity.py
│   ├── test_pm_agent_forward.py
│   ├── test_pm_mirror_safeguard.py
│   ├── test_pm_multi_agent_mirror.py
│   ├── test_pm_orchestrator_codex.py
│   ├── test_pm_orchestrator_codex_local.py
│   ├── test_pm_orchestrator_flow.py
│   ├── test_pm_upload_tasks.py
│   ├── test_pm_workdirs.py
│   ├── test_provider_select.py
│   ├── test_providers.py
│   ├── test_reconcile_active_task_flags.py
│   ├── test_security.py
│   ├── test_slash_mcp.py
│   ├── test_sse.py
│   ├── test_streaming.py
│   ├── test_task_registry_mcp.py
│   ├── test_task_registry_transitions.py
│   ├── test_tasks_export.py
│   ├── test_ui.py
│   ├── test_ui_apply.py
│   ├── test_ui_apply_simulated.py
│   ├── test_ui_preview.py
│   └── test_ui_tree.py
├── tools
│   ├── apply_patch.sh
│   ├── check_network.py
│   ├── codex_adapter_bench.py
│   ├── codex_local_adapter.py
│   ├── codex_mcp_smoke.py
│   ├── codex_proto.js
│   ├── dev.sh
│   ├── kill_dev.sh
│   ├── make_snapshots.py
│   ├── pm_task_stream_listener.py
│   ├── print_task_history.py
│   ├── run_adapter.sh
│   ├── run_precommit.sh
│   ├── run_spec_cli.py
│   ├── run_spec_local_probe.py
│   ├── smoke_codex_local.py
│   ├── smoke_codex_local_done.py
│   ├── smoke_tasks.py
│   ├── task_registry_mcp_server.py
│   └── task_registry_mcp_supervisor.py
├── uploads
│   ├── run_spec_agent.md
│   ├── run_spec_multi_agent.md
│   └── spec.md
├── var
│   ├── codex_sessions
│   ├── data.db
│   ├── logs
│   │   ├── dev.jsonl
│   │   ├── dev0.jsonl
│   │   ├── dev1.jsonl
│   │   ├── pm.jsonl
│   │   └── task_registry_mcp.log
│   └── task_registry.db
├── var.bak-20251123103358
│   ├── codex_sessions
│   ├── data.db
│   ├── logs
│   │   ├── dev.jsonl
│   │   ├── pm.jsonl
│   │   └── task_registry_mcp.log
│   └── task_registry.db
└── web
    ├── static
    │   ├── app.js
    │   ├── brand.css
    │   ├── stop.css
    │   └── styles.css
    └── templates
        ├── _file_tree.html
        ├── _message.html
        ├── _messages.html
        ├── _prompts.html
        ├── _timeline.html
        ├── admin.html
        ├── base.html
        ├── index.html
        ├── login.html
        ├── partials
        │   ├── _agents.html
        │   ├── _pane.html
        │   └── _task_registry.html
        ├── tasks.html
        └── tasks_only.html

249 directories, 1476 files
