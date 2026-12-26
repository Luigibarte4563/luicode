"""Pure, validated application settings schema."""

import ipaddress
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .constants import DEFAULT_MODEL, HTTP_CONNECT_TIMEOUT_DEFAULT
from .model_refs import parse_model_fallbacks
from .nim import NimSettings
from .provider_catalog import (
    BEDROCK_DEFAULT_BASE,
    SUPPORTED_PROVIDER_IDS,
)
from .reasoning import ReasoningPreference


def _empty_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def is_loopback_bind_host(host: str) -> bool:
    """Return whether binding this host keeps the proxy on this machine only."""

    normalized = host.strip().strip("[]").casefold()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
OptionalNonEmptyString = Annotated[
    NonEmptyString | None,
    BeforeValidator(_empty_to_none),
]
OptionalModelFallbacks = Annotated[
    tuple[NonEmptyString, ...] | None,
    BeforeValidator(parse_model_fallbacks),
]


def _validate_model_ref(value: str) -> str:
    provider, separator, model = value.partition("/")
    if not separator or not provider:
        raise ValueError(
            "Model must be prefixed with provider type. "
            f"Valid providers: {', '.join(SUPPORTED_PROVIDER_IDS)}. "
            "Format: provider_type/model/name"
        )
    if provider not in SUPPORTED_PROVIDER_IDS:
        supported = ", ".join(f"'{item}'" for item in SUPPORTED_PROVIDER_IDS)
        raise ValueError(f"Invalid provider: '{provider}'. Supported: {supported}")
    if not model:
        raise ValueError("Model reference must include a non-empty model suffix.")
    return value


class Settings(BaseModel):
    """Validated application settings with no file or process I/O."""

    model_config = ConfigDict(
        validate_default=True,
        populate_by_name=True,
        extra="ignore",
    )

    # ==================== OpenAI Platform API ====================
    openai_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENAI_API_KEY"
    )

    # ==================== Azure OpenAI ====================
    azure_openai_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="AZURE_OPENAI_API_KEY"
    )
    azure_openai_base_url: OptionalNonEmptyString = Field(
        default=None, validation_alias="AZURE_OPENAI_BASE_URL"
    )

    # ==================== OpenRouter Config ====================
    open_router_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENROUTER_API_KEY"
    )

    # ==================== Mistral La Plateforme ====================
    mistral_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="MISTRAL_API_KEY"
    )

    # ==================== Mistral Codestral (codestral.mistral.ai) ====================
    codestral_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="CODESTRAL_API_KEY"
    )

    # ==================== DeepSeek Config ====================
    deepseek_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="DEEPSEEK_API_KEY"
    )

    # ==================== Kimi Config ====================
    kimi_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="KIMI_API_KEY"
    )

    # ==================== Kimi Code Subscription ====================
    kimi_code_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="KIMI_CODE_API_KEY"
    )

    # ==================== Wafer Config ====================
    wafer_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="WAFER_API_KEY"
    )

    # ==================== MiniMax Config ====================
    minimax_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="MINIMAX_API_KEY"
    )

    # ==================== OpenCode Zen / OpenCode Go ====================
    # Same key from opencode.ai/auth; Zen uses ``opencode_zen/``, Go uses ``opencode_go/``.
    opencode_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENCODE_API_KEY"
    )

    # ==================== Vercel AI Gateway ====================
    vercel_ai_gateway_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="AI_GATEWAY_API_KEY"
    )

    # ==================== Amazon Bedrock Mantle ====================
    bedrock_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="AWS_BEARER_TOKEN_BEDROCK"
    )
    bedrock_base_url: NonEmptyString = Field(
        default=BEDROCK_DEFAULT_BASE,
        validation_alias="BEDROCK_BASE_URL",
    )

    # ==================== Hugging Face Inference Providers ====================
    huggingface_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="HUGGINGFACE_API_KEY"
    )

    # ==================== Cohere Compatibility API ====================
    cohere_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="COHERE_API_KEY"
    )

    # ==================== SambaNova Cloud ====================
    sambanova_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="SAMBANOVA_API_KEY"
    )

    # ==================== Kilo.ai Config ====================
    kilo_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="KILO_API_KEY"
    )

    # ==================== Z.ai Coding Plan / General API ====================
    zai_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="ZAI_API_KEY"
    )

    # ==================== TokenRouter Config ====================
    tokenrouter_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="TOKENROUTER_API_KEY"
    )

    # ==================== NaraRoute Config ====================
    nararoute_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="NARAROUTE_API_KEY"
    )

    # ==================== Poolside AI (OpenAI-compatible) ====================
    poolside_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="POOLSIDE_API_KEY"
    )

    # ==================== LLM7.io (OpenAI-compatible) ====================
    llm7_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="LLM7_API_KEY"
    )

    # ==================== Lightning AI (OpenAI-compatible) ====================
    lightning_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="LIGHTNING_API_KEY"
    )

    # ==================== Experiential Labs (OpenAI-compatible) ====================
    experiential_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="EXPLABS_API_KEY"
    )

    # ==================== Cheaper Inference (OpenAI-compatible) ====================
    cheaperinference_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="CHEAPER_INFERENCE_API_KEY"
    )

    # ==================== Fireworks AI Config ====================
    fireworks_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="FIREWORKS_API_KEY"
    )

    # ==================== Novita AI Config ====================
    novita_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="NOVITA_API_KEY"
    )

    # ==================== Cloudflare Workers AI Config ====================
    cloudflare_api_token: OptionalNonEmptyString = Field(
        default=None, validation_alias="CLOUDFLARE_API_TOKEN"
    )
    cloudflare_account_id: OptionalNonEmptyString = Field(
        default=None, validation_alias="CLOUDFLARE_ACCOUNT_ID"
    )

    # ==================== Google Gemini (Google AI Studio) ====================
    gemini_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="GEMINI_API_KEY"
    )

    # ==================== Google Vertex AI ====================
    vertex_project_id: OptionalNonEmptyString = Field(
        default=None, validation_alias="VERTEX_PROJECT_ID"
    )
    vertex_location: NonEmptyString = Field(
        default="global", validation_alias="VERTEX_LOCATION"
    )

    # ==================== Groq (OpenAI-compatible) ====================
    groq_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="GROQ_API_KEY"
    )

    # ==================== ClinePass (OpenAI-compatible) ====================
    cline_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="CLINE_API_KEY"
    )

    # ==================== xAI / Grok (OpenAI-compatible) ====================
    xai_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="XAI_API_KEY"
    )

    # ==================== QwenCloud Token Plan (OpenAI-compatible) ====================
    qwencloud_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="QWENCLOUD_API_KEY"
    )

    # ==================== QwenCloud Coding Plan (OpenAI-compatible) ====================
    qwencloud_coding_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="QWENCLOUD_CODING_API_KEY"
    )

    # ==================== Together AI (OpenAI-compatible) ====================
    together_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="TOGETHER_API_KEY"
    )

    # ==================== DeepInfra (OpenAI-compatible) ====================
    deepinfra_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="DEEPINFRA_API_KEY"
    )

    # ==================== SiliconFlow (OpenAI-compatible) ====================
    siliconflow_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="SILICONFLOW_API_KEY"
    )

    # ==================== Nebius Token Factory (OpenAI-compatible) ====================
    nebius_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="NEBIUS_API_KEY"
    )

    # ==================== Chutes (OpenAI-compatible) ====================
    chutes_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="CHUTES_API_KEY"
    )

    # ==================== Featherless AI (OpenAI-compatible) ====================
    featherless_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="FEATHERLESS_API_KEY"
    )

    # ==================== Agnes AI (OpenAI-compatible) ====================
    agnes_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="AGNES_API_KEY"
    )

    # ==================== ZenMux (OpenAI-compatible) ====================
    zenmux_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="ZENMUX_API_KEY"
    )

    # ==================== W&B Inference (OpenAI-compatible) ====================
    wandb_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="WANDB_API_KEY"
    )

    # ==================== Cerebras Inference (OpenAI-compatible) ====================
    cerebras_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="CEREBRAS_API_KEY"
    )

    # ==================== Scaleway (OpenAI-compatible) ====================
    scw_secret_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="SCW_SECRET_KEY"
    )

    # ==================== Ollama Cloud ====================
    ollama_api_key: OptionalNonEmptyString = Field(
        default=None, validation_alias="OLLAMA_API_KEY"
    )

    # ==================== NVIDIA NIM Config ====================
    nvidia_nim_api_key: OptionalNonEmptyString = Field(
        default=None,
        validation_alias="NVIDIA_NIM_API_KEY",
    )

    # ==================== LM Studio Config ====================
    lm_studio_base_url: NonEmptyString = Field(
        default="http://localhost:1234/v1",
        validation_alias="LM_STUDIO_BASE_URL",
    )

    # ==================== Llama.cpp Config ====================
    llamacpp_base_url: NonEmptyString = Field(
        default="http://localhost:8080/v1",
        validation_alias="LLAMACPP_BASE_URL",
    )

    # ==================== Ollama Config ====================
    ollama_base_url: NonEmptyString = Field(
        default="http://localhost:11434",
        validation_alias="OLLAMA_BASE_URL",
    )

    # ==================== Model ====================
    # All Claude model requests are mapped to this single model (fallback)
    # Format: provider_type/model/name
    model: NonEmptyString = Field(
        default=DEFAULT_MODEL,
        validation_alias="MODEL",
    )

    # Per-model overrides (optional, use MODEL when unset)
    # Each can use a different provider
    model_fable: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_FABLE"
    )
    model_opus: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_OPUS"
    )
    model_sonnet: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_SONNET"
    )
    model_haiku: OptionalNonEmptyString = Field(
        default=None, validation_alias="MODEL_HAIKU"
    )
    model_fallbacks: OptionalModelFallbacks = Field(
        default=None,
        validation_alias="MODEL_FALLBACKS",
    )

    # ==================== Per-Provider Proxy ====================
    openai_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENAI_PROXY"
    )
    openai_api_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENAI_API_PROXY"
    )
    xai_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="XAI_PROXY"
    )
    qwencloud_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="QWENCLOUD_PROXY"
    )
    qwencloud_coding_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="QWENCLOUD_CODING_PROXY"
    )
    together_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="TOGETHER_PROXY"
    )
    deepinfra_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="DEEPINFRA_PROXY"
    )
    siliconflow_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="SILICONFLOW_PROXY"
    )
    nebius_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="NEBIUS_PROXY"
    )
    chutes_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CHUTES_PROXY"
    )
    featherless_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="FEATHERLESS_PROXY"
    )
    agnes_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="AGNES_PROXY"
    )
    zenmux_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="ZENMUX_PROXY"
    )
    wandb_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="WANDB_PROXY"
    )
    azure_openai_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="AZURE_OPENAI_PROXY"
    )
    nvidia_nim_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="NVIDIA_NIM_PROXY"
    )
    open_router_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENROUTER_PROXY"
    )
    mistral_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="MISTRAL_PROXY"
    )
    codestral_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CODESTRAL_PROXY"
    )
    lmstudio_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="LMSTUDIO_PROXY"
    )
    llamacpp_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="LLAMACPP_PROXY"
    )
    kimi_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="KIMI_PROXY"
    )
    kimi_code_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="KIMI_CODE_PROXY"
    )
    wafer_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="WAFER_PROXY"
    )
    minimax_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="MINIMAX_PROXY"
    )
    opencode_zen_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENCODE_ZEN_PROXY"
    )
    opencode_go_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OPENCODE_GO_PROXY"
    )
    vercel_ai_gateway_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="VERCEL_AI_GATEWAY_PROXY"
    )
    bedrock_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="BEDROCK_PROXY"
    )
    huggingface_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="HUGGINGFACE_PROXY"
    )
    cohere_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="COHERE_PROXY"
    )
    sambanova_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="SAMBANOVA_PROXY"
    )
    kilo_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="KILO_PROXY"
    )
    zai_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="ZAI_PROXY"
    )
    zai_api_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="ZAI_API_PROXY"
    )
    tokenrouter_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="TOKENROUTER_PROXY"
    )
    nararoute_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="NARAROUTE_PROXY"
    )
    poolside_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="POOLSIDE_PROXY"
    )
    llm7_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="LLM7_PROXY"
    )
    lightning_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="LIGHTNING_PROXY"
    )
    experiential_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="EXPLABS_PROXY"
    )
    cheaperinference_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CHEAPER_INFERENCE_PROXY"
    )
    fireworks_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="FIREWORKS_PROXY"
    )
    novita_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="NOVITA_PROXY"
    )
    cloudflare_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CLOUDFLARE_PROXY"
    )
    gemini_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="GEMINI_PROXY"
    )
    vertex_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="VERTEX_PROXY"
    )
    groq_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="GROQ_PROXY"
    )
    cline_pass_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CLINE_PASS_PROXY"
    )
    cerebras_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="CEREBRAS_PROXY"
    )
    scw_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="SCW_PROXY"
    )
    ollama_cloud_proxy: OptionalNonEmptyString = Field(
        default=None, validation_alias="OLLAMA_CLOUD_PROXY"
    )
    # ==================== Provider Rate Limiting ====================
    provider_rate_limit: int = Field(default=60, validation_alias="PROVIDER_RATE_LIMIT")
    provider_rate_window: int = Field(
        default=60, validation_alias="PROVIDER_RATE_WINDOW"
    )
    provider_max_concurrency: int = Field(
        default=8, validation_alias="PROVIDER_MAX_CONCURRENCY"
    )
    provider_stream_holdback_seconds: float = Field(
        default=0.0,
        ge=0.0,
        allow_inf_nan=False,
        # Opt-in invisible-retry window. When positive, the first
        # PROVIDER_STREAM_HOLDBACK_SECONDS of SSE are retained so an early
        # upstream cutoff can be retried without the client observing a partial
        # response. Every request pays this delay, so it defaults to disabled.
        validation_alias="PROVIDER_STREAM_HOLDBACK_SECONDS",
    )
    provider_progress_timeout: float = Field(
        default=600.0,
        gt=0,
        # Responses metadata adds 60 seconds before encoding this as a u64.
        # The next representable float below 2**64 leaves more than that margin.
        lt=float(1 << 64),
        allow_inf_nan=False,
        validation_alias="PROVIDER_PROGRESS_TIMEOUT",
    )

    # ==================== Daily Cost Budget (warn only) ====================
    cost_budget_daily: float = Field(
        default=0.0,
        ge=0.0,
        allow_inf_nan=False,
        validation_alias="COST_BUDGET_DAILY",
    )
    cost_budget_alert_threshold: float = Field(
        default=0.8,
        gt=0.0,
        le=1.0,
        allow_inf_nan=False,
        validation_alias="COST_BUDGET_ALERT_THRESHOLD",
    )
    reasoning_policy: ReasoningPreference = Field(
        default=ReasoningPreference.CLIENT,
        validation_alias="REASONING_POLICY",
    )
    reasoning_fable: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_FABLE",
    )
    reasoning_opus: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_OPUS",
    )
    reasoning_sonnet: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_SONNET",
    )
    reasoning_haiku: ReasoningPreference = Field(
        default=ReasoningPreference.INHERIT,
        validation_alias="REASONING_HAIKU",
    )

    # ==================== HTTP Client Timeouts ====================
    http_read_timeout: float = Field(
        default=120.0, validation_alias="HTTP_READ_TIMEOUT"
    )
    http_write_timeout: float = Field(
        default=10.0, validation_alias="HTTP_WRITE_TIMEOUT"
    )
    http_connect_timeout: float = Field(
        default=HTTP_CONNECT_TIMEOUT_DEFAULT,
        validation_alias="HTTP_CONNECT_TIMEOUT",
    )

    # ==================== Fast Prefix Detection ====================
    fast_prefix_detection: bool = Field(
        default=True,
        validation_alias="FAST_PREFIX_DETECTION",
    )

    # ==================== Optimizations ====================
    enable_network_probe_mock: bool = Field(
        default=True,
        validation_alias="ENABLE_NETWORK_PROBE_MOCK",
    )
    enable_title_generation_skip: bool = Field(
        default=True,
        validation_alias="ENABLE_TITLE_GENERATION_SKIP",
    )
    enable_suggestion_mode_skip: bool = Field(
        default=True,
        validation_alias="ENABLE_SUGGESTION_MODE_SKIP",
    )
    enable_filepath_extraction_mock: bool = Field(
        default=True,
        validation_alias="ENABLE_FILEPATH_EXTRACTION_MOCK",
    )

    # ==================== Local web server tools (web_search / web_fetch) ====================
    # On by default to match Claude Code's normal web-tool availability.
    enable_web_server_tools: bool = Field(
        default=True, validation_alias="ENABLE_WEB_SERVER_TOOLS"
    )
    # Comma-separated URL schemes allowed for web_fetch (default: http,https).
    web_fetch_allowed_schemes: NonEmptyString = Field(
        default="http,https", validation_alias="WEB_FETCH_ALLOWED_SCHEMES"
    )
    # When true, skip private/loopback/link-local IP blocking for web_fetch (lab only).
    web_fetch_allow_private_networks: bool = Field(
        default=False, validation_alias="WEB_FETCH_ALLOW_PRIVATE_NETWORKS"
    )

    # ==================== Debug / diagnostic logging (avoid sensitive content) ====================
    # Minimum log level for the JSON file sink (DEBUG, INFO, WARNING, ERROR, CRITICAL).
    log_level: NonEmptyString = Field(default="INFO", validation_alias="LOG_LEVEL")
    # When false (default), API and SSE helpers log only metadata (counts, lengths, ids).
    log_raw_api_payloads: bool = Field(
        default=False, validation_alias="LOG_RAW_API_PAYLOADS"
    )
    log_raw_sse_events: bool = Field(
        default=False, validation_alias="LOG_RAW_SSE_EVENTS"
    )
    # When false (default), unhandled exceptions log only type + route metadata (no message/traceback).
    log_api_error_tracebacks: bool = Field(
        default=False, validation_alias="LOG_API_ERROR_TRACEBACKS"
    )
    # When true, log full Claude CLI stderr, non-JSON lines, and parser error text.
    log_raw_cli_diagnostics: bool = Field(
        default=False, validation_alias="LOG_RAW_CLI_DIAGNOSTICS"
    )

    # ==================== NIM Settings ====================
    nim: NimSettings = Field(default_factory=NimSettings)

    # ==================== Server ====================
    # Loopback by default: this proxy can spend the configured provider
    # credentials, so it must stay unreachable from the network unless the
    # operator opts in explicitly.
    host: NonEmptyString = Field(default="127.0.0.1", validation_alias="HOST")
    port: int = Field(default=8082, validation_alias="PORT")
    open_admin_browser: bool = Field(
        default=False, validation_alias="LUICODE_OPEN_BROWSER"
    )
    proxy_auth_enabled: bool = Field(
        default=False,
        validation_alias="PROXY_AUTH_ENABLED",
    )
    proxy_auth_token: NonEmptyString = Field(
        default="luicode",
        validation_alias="ANTHROPIC_AUTH_TOKEN",
    )
    # Request safety limits (0 disables a limit). Applied to proxy API routes.
    max_request_body_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=0,
        validation_alias="LUICODE_MAX_REQUEST_BODY_BYTES",
    )
    proxy_rate_limit_per_minute: int = Field(
        default=0,
        ge=0,
        validation_alias="LUICODE_PROXY_RATE_LIMIT_PER_MINUTE",
    )

    # ==================== Performance ====================
    # When true (default), defer provider model discovery until first request.
    lazy_discovery: bool = Field(
        default=True, validation_alias="LUICODE_LAZY_DISCOVERY"
    )
    # Maximum concurrent provider discovery tasks (default 3).
    max_concurrent_discovery: int = Field(
        default=3, validation_alias="LUICODE_MAX_CONCURRENT_DISCOVERY", ge=1
    )
    # TTL in seconds for model catalog cache file (default 300 = 5 min).
    catalog_cache_ttl: int = Field(
        default=300, validation_alias="LUICODE_CATALOG_CACHE_TTL", ge=0
    )
    # TTL in seconds for health check results cache (default 60 = 1 min).
    health_check_cache_ttl: int = Field(
        default=60, validation_alias="LUICODE_HEALTH_CHECK_CACHE_TTL", ge=0
    )
    # Idle timeout in seconds for provider runtime (default 300 = 5 min).
    # When no requests have been made for this duration, the provider runtime
    # is cleaned up and lazily recreated on the next request.
    provider_idle_timeout: int = Field(
        default=300, validation_alias="LUICODE_PROVIDER_IDLE_TIMEOUT", ge=0
    )

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in valid:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(valid)}, got {v!r}")
        return upper

    @field_validator("reasoning_policy")
    @classmethod
    def validate_root_reasoning_policy(
        cls, value: ReasoningPreference
    ) -> ReasoningPreference:
        if value is ReasoningPreference.INHERIT:
            raise ValueError("REASONING_POLICY cannot inherit")
        return value

    @field_validator("web_fetch_allowed_schemes")
    @classmethod
    def validate_web_fetch_allowed_schemes(cls, v: str) -> str:
        schemes = [part.strip().lower() for part in v.split(",") if part.strip()]
        if not schemes:
            raise ValueError("web_fetch_allowed_schemes must list at least one scheme")
        for scheme in schemes:
            if not scheme.isascii() or not scheme.isalpha():
                raise ValueError(
                    f"Invalid URL scheme in web_fetch_allowed_schemes: {scheme!r}"
                )
        return ",".join(schemes)

    @field_validator(
        "model", "model_fable", "model_opus", "model_sonnet", "model_haiku"
    )
    @classmethod
    def validate_model_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_model_ref(v)

    @field_validator("model_fallbacks")
    @classmethod
    def validate_model_fallbacks(
        cls, value: tuple[str, ...] | None
    ) -> tuple[str, ...] | None:
        if value is None:
            return None
        validated = tuple(_validate_model_ref(model_ref) for model_ref in value)
        if len(validated) != len(set(validated)):
            raise ValueError("MODEL_FALLBACKS must not contain duplicate model refs.")
        return validated

    @model_validator(mode="after")
    def check_network_exposure(self) -> Settings:
        """Refuse an unauthenticated proxy that the network can reach."""

        if not is_loopback_bind_host(self.host) and not self.proxy_auth_enabled:
            raise ValueError(
                f"HOST={self.host} exposes the provider proxy to your network while "
                "PROXY_AUTH_ENABLED is false. Set PROXY_AUTH_ENABLED=true and "
                "ANTHROPIC_AUTH_TOKEN to a shared secret, or bind HOST=127.0.0.1."
            )
        if (
            self.proxy_auth_enabled
            and self.proxy_auth_token.strip().lower() == "luicode"
        ):
            raise ValueError(
                "PROXY_AUTH_ENABLED is true but ANTHROPIC_AUTH_TOKEN is the "
                "default placeholder. Set a strong shared secret."
            )
        return self
