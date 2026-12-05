"""Agent Card published by the Documentation Agent."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import Any

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentSkill,
    AuthorizationCodeOAuthFlow,
    OAuth2SecurityScheme,
    OAuthFlows,
)

from documentation_agent.config import Settings

AGENT_NAME = "Documentation Agent"
SKILL_ID = "documentation-search"
PROTOCOL_VERSION = "0.3.0"
FALLBACK_VERSION = "0.1.0"
OAUTH_SCHEME_NAME = "oauth2"


def _package_version() -> str:
    try:
        return version("documentation-agent")
    except PackageNotFoundError:
        return FALLBACK_VERSION


def build_agent_card(settings: Settings) -> AgentCard:
    security: list[dict[str, list[str]]] = []
    security_schemes: dict[str, Any] = {}
    extensions: list[AgentExtension] | None = None

    if settings.oauth_required:
        auth = settings.a2a_auth
        required_scopes = list(auth.required_scopes)
        security = [{OAUTH_SCHEME_NAME: required_scopes}]
        security_schemes = {
            OAUTH_SCHEME_NAME: OAuth2SecurityScheme(
                description=(
                    "OAuth token required for A2A access and delegated "
                    "MCP retrieval."
                ),
                flows=OAuthFlows(
                    authorization_code=AuthorizationCodeOAuthFlow(
                        authorization_url=auth.authorization_url,
                        token_url=auth.token_url,
                        refresh_url=auth.token_url,
                        scopes={
                            scope: "Required caller authorization."
                            for scope in required_scopes
                        },
                    )
                ),
            )
        }
        if auth.dcr.enabled:
            extensions = [
                AgentExtension(
                    uri=auth.dcr.extension_uri,
                    description="Optional dynamic client registration endpoint.",
                    params={
                        "registration_endpoint": auth.dcr.registration_endpoint
                    },
                )
            ]

    return AgentCard(
        name=AGENT_NAME,
        description=(
            "Documentation agent that reasons with its own language model "
            "and uses LCORE over A2A as a retrieval sidecar."
        ),
        url=settings.rpc_url,
        version=_package_version(),
        protocol_version=PROTOCOL_VERSION,
        preferred_transport="JSONRPC",
        capabilities=AgentCapabilities(
            streaming=False,
            push_notifications=False,
            state_transition_history=False,
            extensions=extensions,
        ),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        security=security,
        security_schemes=security_schemes,
        skills=[
            AgentSkill(
                id=SKILL_ID,
                name="Documentation Search",
                description=(
                    "Decides when to clarify, searches the one MCP server "
                    "configured in LCORE, and answers with evidence it can "
                    "verify."
                ),
                tags=["documentation", "search"],
                input_modes=["text/plain"],
                output_modes=["text/plain"],
            )
        ],
    )
