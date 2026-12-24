from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    aws_access_key_id: str = Field(..., description="AWS Access Key ID")
    aws_secret_access_key: str = Field(..., description="AWS Secret Access Key")
    aws_region: str = Field(..., description="AWS Region Code")
    aws_endpoint_url: str = Field(..., description="AWS Endpoint URL for S3/Drive")
    s3_pdf_bucket: str = Field(..., description="Bucket holding the uploaded PDFs")
    s3_parsed_mds: str = Field(..., description="Bucket holding the parsed markdown files")
    temp_pd_dir: str = Field(..., description="Local root directory for scratch files")
    temp_pdf_folder: str = Field(..., description="Sub-folder of TEMP_PD_DIR for PDFs")
    temp_md_folder: str = Field(..., description="Sub-folder of TEMP_PD_DIR for markdown")
    api_host: str = Field("0.0.0.0", description="Host the FastAPI server binds to")
    api_port: int = Field(8000, description="Port the FastAPI server listens on")
    temporal_host: str = Field("localhost:7233", description="host:port of the Temporal frontend service")
    temporal_namespace: str = Field("default", description="Temporal namespace the worker and client use")
    temporal_task_queue: str = Field("process_pdf_queue", description="Task queue the workflow and activities are polled from")
    log_level: str = Field("INFO", description="Root log level: DEBUG, INFO, WARNING, ERROR")
    run_worker_in_api: bool = Field(False, description="Run the Temporal worker inside the API process")
    # empty leaves every route open, which is fine on a laptop and nowhere else;
    # presentation/auth.py warns at startup when it is
    api_key: str = Field("", description="Shared secret required on the X-API-Key header")

    # LLM
    llm_provider: str = Field("openrouter", description="Which LLMInterface implementation the factory returns")
    llm_timeout_seconds: float = Field(300, description="Per-call timeout for an LLM request")
    llm_max_tokens: int = Field(16000, description="Maximum tokens the model may generate")
    llm_temperature: float = Field(0.2, description="Sampling temperature; legal advice wants determinism")
    openrouter_api_key: str = Field("", description="OpenRouter API key")
    openrouter_model: str = Field("deepseek/deepseek-v4.1-flash", description="OpenRouter model id")
    openrouter_base_url: str = Field("https://openrouter.ai/api/v1", description="OpenRouter API base URL")

    # NVIDIA's hosted models, OpenAI-compatible. LLM_PROVIDER=nvidia
    nvidia_api_key: str = Field("", description="NVIDIA API key (nvapi-...)")
    nvidia_base_url: str = Field("https://integrate.api.nvidia.com/v1", description="NVIDIA API base URL")
    nvidia_model: str = Field("nvidia/nemotron-3.5-super-vl-120b-a12b", description="Which NVIDIA-hosted model answers")
    # measured on one 33,000-character contract: no reply within 105s thinking,
    # and 11 risks in 37s without
    nvidia_think: bool = Field(False, description="Let a reasoning model think before answering")

    # a model on this machine: free per call, slower, and weaker. LLM_PROVIDER=ollama
    ollama_base_url: str = Field("http://localhost:11434", description="Base URL of the local Ollama server")
    ollama_model: str = Field("gemma4:e4b", description="Which `ollama list` model answers")
    # Ollama does NOT use a model's full context by default; it truncates to its
    # own much smaller default, which would feed the model half a contract and
    # let it report no risks in the half it never saw
    ollama_context_tokens: int = Field(32768, description="num_ctx: the context window actually used")
    # measured here: the same answer took 26.1s thinking and 0.5s without, and
    # on a long prompt the reasoning ate the whole reply budget
    ollama_think: bool = Field(False, description="Let a reasoning model think before answering")
    # its own timeout, not LLM_TIMEOUT_SECONDS: a hosted API answers a long
    # contract in under a minute and an 8B on a laptop takes several, so one
    # number for both gives up on replies that were still arriving. Two of 25
    # contracts were lost that way before this existed.
    ollama_timeout_seconds: float = Field(900, description="Per-call timeout for a local model")

    # clauses and their vectors; docker-compose.yml starts one that matches this
    database_url: str = Field("postgresql+psycopg://legal:legal@localhost:5434/legal", description="PostgreSQL with pgvector")

    # searching the contracts by meaning: a local model, so nothing leaves the machine
    embedding_model: str = Field("qwen3-embedding:8b", description="Ollama model that embeds clauses")
    embedding_dimensions: int = Field(1024, description="Shorten vectors to this many numbers; 0 keeps the model's own")
    embedding_batch_size: int = Field(32, description="Clauses embedded per request")
    embedding_timeout_seconds: float = Field(120, description="Timeout for one embedding request")

    # accounts: who may see what. Off, the API is open or behind API_KEY, as before
    accounts_enabled: bool = Field(False, description="People sign in, and see only their own projects")
    session_days: int = Field(7, description="How long a sign-in lasts")

    # a second reading of the best clauses found; docker compose --profile rerank starts it
    reranker_enabled: bool = Field(False, description="Let a cross-encoder put the found clauses in order")
    reranker_url: str = Field("http://127.0.0.1:8083", description="Where the reranker runs")
    reranker_timeout_seconds: float = Field(20, description="Past this the search answers in its own order")

    # tracing with Langfuse, off unless enabled
    langfuse_enabled: bool = Field(False, description="Send traces of the model calls to Langfuse")
    langfuse_host: str = Field("http://localhost:3000", description="Where Langfuse runs")
    langfuse_public_key: str = Field("", description="Langfuse project public key (pk-lf-...)")
    langfuse_secret_key: str = Field("", description="Langfuse project secret key (sk-lf-...)")
    langfuse_environment: str = Field("development", description="Environment shown on every trace")
    # the prompts hold the contracts, which are confidential
    langfuse_record_text: bool = Field(False, description="Record prompts and replies, not only their size")

    # legal advice pipeline
    s3_legal_advice: str = Field("legaladvice", description="Bucket the advice JSON lands in")
    s3_projects: str = Field("projects", description="Bucket holding everything that belongs to a project")
    legal_task_queue: str = Field("legal_advice_queue", description="Task queue for the legal review workflow")
    legal_max_concurrent_pdfs: int = Field(10, description="How many PDFs the workflow processes at once")
    # 50 CUAD contracts: smaller parts find more, see docs/prompts.md
    legal_pages_per_batch: int = Field(5, description="Pages per LLM call")
    legal_prompt_version: int = Field(0, description="Which version of the review prompt to use; 0 is the newest")
    legal_second_look_version: int = Field(0, description="Which version of the second-look prompt to use; 0 is the newest")
    legal_second_look: bool = Field(True, description="Read the clauses no risk was quoted from a second time")
    legal_citation_tries: int = Field(2, description="How often the model may correct citations that failed a check")
    legal_citation_look_up: bool = Field(True, description="Look up the quotes that are still not in the contract")
    legal_max_pdfs: int = Field(20, description="Most PDFs accepted in one request")
    max_upload_bytes: int = Field(25 * 1024 * 1024, description="Largest single PDF the service accepts")
    max_request_bytes: int = Field(100 * 1024 * 1024, description="Largest total upload in one request")
    idempotency_db_path: str = Field("idempotency.sqlite3", description="SQLite database for request idempotency records")
    human_input_timeout_seconds: float = Field(3600, description="How long to wait for a human before continuing")

    # emailed reports; with no SMTP_HOST the review simply does not send one
    smtp_host: str = Field("", description="SMTP server the report is sent through")
    smtp_port: int = Field(587, description="SMTP port; 587 for STARTTLS, 25 for a local relay")
    smtp_username: str = Field("", description="SMTP username; empty for a relay that needs no login")
    smtp_password: str = Field("", description="SMTP password")
    smtp_from: str = Field("", description="Address the report is sent from")
    smtp_use_tls: bool = Field(True, description="Upgrade the connection with STARTTLS")
    smtp_timeout_seconds: float = Field(30, description="Timeout for the SMTP conversation")

    # voice: the ASR and TTS models run in their own process (voice/)
    voice_service_url: str = Field("http://127.0.0.1:8100", description="Base URL of the voice service")
    voice_timeout_seconds: float = Field(120, description="Timeout for a transcription or a synthesis")
    asr_provider: str = Field("voice_service", description="Which ASRInterface implementation the factory returns")
    tts_provider: str = Field("voice_service", description="Which TTSInterface implementation the factory returns")
    tts_voice: str = Field("Ryan", description="Which of the service's voices speaks the answers")
    tts_language: str = Field("English", description="Language hint for both transcription and synthesis")
    chat_context_characters: int = Field(12000, description="How much document text one chat answer may be given")
    store_audio: bool = Field(True, description="Keep the recordings in the bucket beside the chat thread")

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).parent.parent / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    @field_validator("*", mode="after")
    @classmethod
    def strip_whitespace(cls, value: str) -> str:
        """
        Cleans up values that arrive with stray spaces or quotes.

        python-dotenv strips surrounding quotes, docker's --env-file does not,
        so the same .env line can reach us either way.
        """
        if not isinstance(value, str):
            return value

        value = value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1].strip()

        return value

    @property
    def temp_root(self) -> Path:
        # anchored to the project root so the scratch dirs do not follow the cwd
        return Path(__file__).parent.parent / self.temp_pd_dir

    @property
    def temp_pdf_path(self) -> Path:

        path = self.temp_root / self.temp_pdf_folder

        # maek sure tha path exits
        path.mkdir(parents=True, exist_ok=True)

        return path

    @property
    def temp_md_path(self) -> Path:

        path = self.temp_root / self.temp_md_folder

        # maek sure tha path exits
        path.mkdir(parents=True, exist_ok=True)

        return path

    @property
    def idempotency_path(self) -> Path:
        """The durable local path used to claim retried submissions."""
        path = Path(self.idempotency_db_path)
        return path if path.is_absolute() else self.temp_root / path


_settings_instance = None


def get_setting() -> Settings:
    """
    Returns a singleton instance of the Settings object,
    automatically loaded from the .env file by Pydantic.
    """
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance
