import os

providers_dir = (
    r"C:\Users\Administrator\Desktop\Project Agentic\luicode\tests\providers"
)

# Map provider test files to xdist groups
provider_groups = {
    "anthropic": ["test_anthropic"],
    "openai_chat": ["test_openai_chat"],
    "openai_responses": ["test_openai_responses"],
    "openai_api": ["test_openai_api"],
    "openai_codex": ["test_openai_codex"],
    "gemini": ["test_gemini"],
    "vertex": ["test_vertex"],
    "bedrock": ["test_bedrock"],
    "azure_openai": ["test_azure_openai"],
    "groq": ["test_groq"],
    "groq_tpm": ["test_groq_tpm"],
    "groq_reasoning": ["test_groq_reasoning"],
    "claude": ["test_claude"],
    "github_copilot": ["test_github_copilot"],
    "copilot": ["test_copilot"],
    "nvidia_nim": ["test_nvidia_nim", "test_nim"],
    "deepseek": ["test_deepseek"],
    "mistral": ["test_mistral"],
    "cohere": ["test_cohere"],
    "ollama": ["test_ollama"],
    "llamacpp": ["test_llamacpp"],
    "lmstudio": ["test_lmstudio"],
    "open_router": ["test_open_router"],
    "fireworks": ["test_fireworks"],
    "together": ["test_together"],
    "sambanova": ["test_sambanova"],
    "cerebras": ["test_cerebras"],
    "deepinfra": ["test_deepinfra"],
    "perplexity": ["test_perplexity"],
    "xai": ["test_xai"],
    "zai": ["test_zai"],
    "cloudflare": ["test_cloudflare"],
    "huggingface": ["test_huggingface"],
    "wafer": ["test_wafer"],
    "vercel": ["test_vercel"],
    "wandb": ["test_wandb"],
    "kilo": ["test_kilo"],
    "opencode": ["test_opencode"],
    "poolside": ["test_poolside"],
    "cheaperinference": ["test_cheaperinference"],
    "featherless": ["test_featherless"],
    "chutes": ["test_chutes"],
    "siliconflow": ["test_siliconflow"],
    "nebius": ["test_nebius"],
    "novita": ["test_novita"],
    "nararoute": ["test_nararoute"],
    "zenmux": ["test_zenmux"],
    "qwencloud": ["test_qwencloud"],
    "kimi": ["test_kimi"],
    "kimi_code": ["test_kimi_code"],
    "lightning": ["test_lightning"],
    "llm7": ["test_llm7"],
    "minimax": ["test_minimax"],
    "agnese": ["test_agnes"],
    "experiential": ["test_experiential"],
    "subagent": ["test_subagent"],
    "cline_pass": ["test_cline_pass"],
    "model_discovery": ["test_model_discovery"],
    "model_token_limit": ["test_model_token_limit"],
    "reasoning_compat": ["test_reasoning_compat", "test_reasoning_capabilities"],
    "messages_request": ["test_messages_request"],
    "stream": ["test_stream_startup", "test_stream_recovery", "test_streaming_errors"],
    "history": ["test_history_transports", "test_history_corrections"],
    "endpoint_context": ["test_endpoint_context"],
    "request_recovery": ["test_request_recovery"],
    "failure": ["test_failure_policy", "test_execution_failure"],
    "provider_admission": ["test_provider_admission"],
    "provider_runtime": ["test_provider_runtime"],
    "provider_client": ["test_provider_client"],
    "credential": ["test_credential_validation"],
    "converter": ["test_converter"],
    "parsers": ["test_parsers"],
    "sdk_stream": ["test_sdk_stream"],
    "transport_logging": ["test_provider_transport_logging"],
}

for filename in os.listdir(providers_dir):
    if not filename.endswith(".py") or filename in [
        "support.py",
        "request_factory.py",
        "copilot_support.py",
    ]:
        continue

    filepath = os.path.join(providers_dir, filename)
    with open(filepath) as f:
        content = f.read()

    if "@pytest.mark.xdist_group" in content:
        continue

    # Find matching group
    group = "providers_general"
    for g, patterns in provider_groups.items():
        for p in patterns:
            if p in filename:
                group = f"providers_{g}"
                break
        if group != "providers_general":
            break

    # Add xdist_group marker at module level (after all imports)
    lines = content.split("\n")
    insert_idx = 0
    in_multiline_import = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        # Track multi-line imports (ending with \ or starting with ( )
        if stripped.startswith("import ") or stripped.startswith("from "):
            insert_idx = i + 1
            in_multiline_import = stripped.endswith("\\") or "(" in stripped
        elif in_multiline_import:
            insert_idx = i + 1
            if stripped.endswith(")") or stripped.endswith("\\"):
                in_multiline_import = False
            else:
                in_multiline_import = True
        elif (
            line.strip()
            and not line.startswith("#")
            and not line.startswith('"""')
            and not line.startswith("@")
            and insert_idx > 0
        ):
            break

    # Insert after imports
    lines.insert(insert_idx, f'\n@pytest.mark.xdist_group("{group}")\n')

    with open(filepath, "w") as f:
        f.write("\n".join(lines))

    print(f"Added xdist_group({group}) to {filename}")

print("Done")
