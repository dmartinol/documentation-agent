"""Agent Card published by the knowledge search service."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    AuthorizationCodeOAuthFlow,
    OAuth2SecurityScheme,
    OAuthFlows,
)

from knowledge_agent.config import Settings

AGENT_NAME = "Knowledge Search Agent"
SKILL_ID = "knowledge-search"
PROTOCOL_VERSION = "0.3.0"
FALLBACK_VERSION = "0.1.0"


def _package_version() -> str:
    try:
        return version("knowledge-agent")
    except PackageNotFoundError:
        return FALLBACK_VERSION


def build_agent_card(settings: Settings) -> AgentCard:
    security: list[dict[str, list[str]]] = []
    security_schemes: dict[str, OAuth2SecurityScheme] = {}
    if settings.mcp_auth.requires_caller_token:
        scheme_name = "redhat_sso"
        required_scope = settings.a2a_auth.required_scope
        security = [{scheme_name: [required_scope]}]
        security_schemes = {
            scheme_name: OAuth2SecurityScheme(
                description=(
                    "Red Hat SSO token required for delegated Documentation MCP access."
                ),
                flows=OAuthFlows(
                    authorization_code=AuthorizationCodeOAuthFlow(
                        authorization_url=settings.a2a_auth.authorization_url,
                        token_url=settings.a2a_auth.token_url,
                        refresh_url=settings.a2a_auth.token_url,
                        scopes={
                            required_scope: (
                                "Authorize A2A requests and relayed Documentation MCP access."
                            ),
                            "offline_access": (
                                "Allow the UI server to refresh the session token."
                            ),
                        },
                    )
                ),
            )
        }
    return AgentCard(
        name=AGENT_NAME,
        description=(
            "Knowledge search agent that reasons with its own language model "
            "and uses Lightspeed Core Stack over A2A as a retrieval service."
        ),
        url=settings.rpc_url,
        version=_package_version(),
        protocol_version=PROTOCOL_VERSION,
        preferred_transport="JSONRPC",
        capabilities=AgentCapabilities(
            streaming=False,
            push_notifications=False,
            state_transition_history=False,
        ),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        security=security,
        security_schemes=security_schemes,
        skills=[
            AgentSkill(
                id=SKILL_ID,
                name="Knowledge Search",
                description=(
                    "Decides when to clarify, searches the knowledge sources "
                    "configured in LCORE, and answers with the evidence it can "
                    "verify."
                ),
                tags=["knowledge-search", "red-hat"],
                input_modes=["text/plain"],
                output_modes=["text/plain"],
            )
        ],
    )
