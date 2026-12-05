"""FastAPI application exposing the A2A surface."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from typing import cast

from a2a.server.apps import A2AStarletteApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from fastapi import FastAPI
from pydantic_ai.models import Model
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from documentation_agent.agent_card import build_agent_card
from documentation_agent.config import Settings
from documentation_agent.executor import DocumentationSearchExecutor
from documentation_agent.lcore_client import LcoreClient
from documentation_agent.loop import ClosableSearchClient, SearchClient
from documentation_agent.mcp_auth import bearer_token
from documentation_agent.skills import SkillBundle
from documentation_agent.token_auth import (
    DisallowedTokenScope,
    InsufficientTokenScope,
    IntrospectionUnavailable,
    InvalidAccessToken,
    OAuthIntrospector,
    TokenValidator,
)

RPC_PATH = "/a2a"
HEALTH_PATH = "/a2a/health"
CARD_PREFIX = "/.well-known/"

Endpoint = Callable[[Request], Awaitable[Response]]


def build_search_client(settings: Settings) -> ClosableSearchClient:
    """Build the only supported LCORE A2A client."""
    return LcoreClient(settings)


def _find_endpoint(
    routes: Sequence[BaseRoute], path: str, method: str
) -> Endpoint:
    for route in routes:
        if (
            isinstance(route, Route)
            and route.path == path
            and method in (route.methods or set())
        ):
            return cast(Endpoint, route.endpoint)
    raise RuntimeError(f"A2A SDK application is missing the {method} {path} route")


def create_app(
    settings: Settings,
    *,
    search_client: SearchClient | None = None,
    model: Model | None = None,
    skills: SkillBundle | None = None,
    token_validator: TokenValidator | None = None,
) -> FastAPI:
    card = build_agent_card(settings)
    owned_client: ClosableSearchClient | None = None
    client: SearchClient
    if search_client is None:
        owned_client = build_search_client(settings)
        client = owned_client
    else:
        client = search_client

    owned_token_validator: OAuthIntrospector | None = None
    validator = token_validator
    if settings.oauth_required and validator is None:
        owned_token_validator = OAuthIntrospector(settings.a2a_auth)
        validator = owned_token_validator

    handler = DefaultRequestHandler(
        agent_executor=DocumentationSearchExecutor(
            settings, client, model=model, skills=skills
        ),
        task_store=InMemoryTaskStore(),
    )
    sdk_app = A2AStarletteApplication(
        agent_card=card,
        http_handler=handler,
    ).build()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if owned_token_validator is not None:
            await owned_token_validator.aclose()
        if owned_client is not None:
            await owned_client.aclose()

    app = FastAPI(title=card.name, version=card.version, lifespan=lifespan)

    @app.middleware("http")
    async def authenticate_delegated_requests(
        request: Request, call_next
    ) -> Response:
        if (
            not settings.oauth_required
            or request.method != "POST"
            or request.url.path != RPC_PATH
        ):
            return await call_next(request)

        token = bearer_token(request.headers)
        if token is None:
            return JSONResponse(
                {"error": "unauthorized", "message": "A bearer token is required."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        if validator is None:
            return JSONResponse(
                {"error": "authentication_unavailable"}, status_code=503
            )
        try:
            await validator.validate(token)
        except InvalidAccessToken:
            return JSONResponse(
                {"error": "unauthorized", "message": "The bearer token is invalid."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        except InsufficientTokenScope:
            return JSONResponse(
                {"error": "forbidden", "message": "The bearer token lacks the required scope."},
                status_code=403,
                headers={"WWW-Authenticate": 'Bearer error="insufficient_scope"'},
            )
        except DisallowedTokenScope:
            return JSONResponse(
                {"error": "forbidden", "message": "The bearer token carries a disallowed scope."},
                status_code=403,
                headers={"WWW-Authenticate": 'Bearer error="insufficient_scope"'},
            )
        except IntrospectionUnavailable:
            return JSONResponse(
                {"error": "authentication_unavailable"}, status_code=503
            )
        return await call_next(request)

    app.add_api_route(
        RPC_PATH,
        _find_endpoint(sdk_app.routes, "/", "POST"),
        methods=["POST"],
        include_in_schema=False,
    )
    for route in sdk_app.routes:
        if isinstance(route, Route) and route.path.startswith(CARD_PREFIX):
            app.add_api_route(
                route.path,
                cast(Endpoint, route.endpoint),
                methods=sorted(route.methods or {"GET"}),
                include_in_schema=False,
            )

    @app.get(HEALTH_PATH)
    async def health() -> dict[str, str]:
        return {
            "status": "healthy",
            "service": "documentation-agent",
            "version": card.version,
        }

    return app
