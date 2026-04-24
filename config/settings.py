from functools import lru_cache
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Anthropic
    anthropic_api_key: SecretStr = Field(..., alias="ANTHROPIC_API_KEY")

    # Azure DevOps
    azure_devops_org: str = Field("", alias="AZURE_DEVOPS_ORG")
    azure_devops_project: str = Field("", alias="AZURE_DEVOPS_PROJECT")
    azure_devops_pat: SecretStr = Field(SecretStr(""), alias="AZURE_DEVOPS_PAT")

    # D365 environment
    d365_base_url: str = Field("", alias="D365_BASE_URL")
    d365_tenant_id: str = Field("", alias="D365_TENANT_ID")
    d365_client_id: str = Field("", alias="D365_CLIENT_ID")
    d365_client_secret: SecretStr = Field(SecretStr(""), alias="D365_CLIENT_SECRET")

    # AOT / build paths
    d365_aot_root: str = Field("/K/AosService/PackagesLocalDirectory", alias="D365_AOT_ROOT")
    d365_model_name: str = Field("CustomModel", alias="D365_MODEL_NAME")
    d365_publisher_name: str = Field("Contoso", alias="D365_PUBLISHER_NAME")
    d365_build_output_dir: str = Field("/K/AosService/PackagesLocalDirectory", alias="D365_BUILD_OUTPUT_DIR")
    msbuild_path: str = Field("msbuild", alias="MSBUILD_PATH")

    # MCP server
    mcp_transport: str = Field("stdio", alias="MCP_TRANSPORT")
    mcp_sse_host: str = Field("127.0.0.1", alias="MCP_SSE_HOST")
    mcp_sse_port: int = Field(8765, alias="MCP_SSE_PORT")

    # Agent models
    orchestrator_model: str = Field("claude-opus-4-7", alias="ORCHESTRATOR_MODEL")
    architect_model: str = Field("claude-opus-4-7", alias="ARCHITECT_MODEL")
    developer_model: str = Field("claude-sonnet-4-6", alias="DEVELOPER_MODEL")
    summary_model: str = Field("claude-haiku-4-5-20251001", alias="SUMMARY_MODEL")
    tester_model: str = Field("claude-sonnet-4-6", alias="TESTER_MODEL")

    # Retry limits
    max_compile_retries: int = Field(5, alias="MAX_COMPILE_RETRIES")
    max_test_retries: int = Field(3, alias="MAX_TEST_RETRIES")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
