from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CHART = REPO / "charts" / "documentation-agent"

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None, reason="helm is not installed"
)


@pytest.fixture(scope="session", autouse=True)
def chart_dependency() -> None:
    result = subprocess.run(
        ["helm", "dependency", "update", "--skip-refresh", str(CHART)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _render(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["helm", "template", "test", str(CHART), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _rendered(*args: str) -> str:
    result = _render(*args)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_agent_and_lcore_share_one_pod_without_lcore_service() -> None:
    output = _rendered()

    assert output.count("kind: Deployment") == 1
    assert output.count("kind: Service") == 1
    assert "name: documentation-agent" in output
    assert "name: lcore" in output
    assert "kind: Route" not in output
    assert "# Source: documentation-agent/templates/agent-service.yaml" in output
    assert "lcore-service.yaml" not in output


def test_agent_uses_only_lcore_a2a_in_pod() -> None:
    output = _rendered()

    assert 'LCORE_RETRIEVER: "a2a"' in output
    assert (
        'LCORE_AGENT_CARD_URL: "http://127.0.0.1:8080'
        '/.well-known/agent-card.json"' in output
    )
    assert "LCORE_REST_URL" not in output


def test_chart_renders_exactly_one_configurable_mcp_server() -> None:
    output = _rendered(
        "--set-string",
        "lcore.mcpServers[0].name=docs",
        "--set-string",
        "lcore.mcpServers[0].url=https://mcp.example.test/mcp",
    )
    mcp = output[output.index("mcp_servers:") :].split("customization:", 1)[0]

    assert mcp.count("- name:") == 1
    assert 'name: "docs"' in mcp
    assert 'url: "https://mcp.example.test/mcp"' in mcp
    assert "authorization_headers:" in mcp
    assert "Authorization: oauth" in mcp


def test_chart_reuses_one_model_triplet_for_agent_and_lcore() -> None:
    output = _rendered(
        "--set-string",
        "agent.llm.baseUrl=https://model.example.test/v1",
        "--set-string",
        "agent.llm.model=vendor/model",
    )

    assert 'AGENT_LLM_BASE_URL: "https://model.example.test/v1"' in output
    assert 'AGENT_LLM_MODEL: "vendor/model"' in output
    assert output.count("key: AGENT_LLM_API_KEY") == 2
    assert 'default_model: "vendor/model"' in output

    inference = output[output.index("inference:") :].split("mcp_servers:", 1)[0]
    assert inference.count('base_url: "https://model.example.test/v1"') == 2
    assert "config:" in inference
    assert "api_key: ${env.AGENT_LLM_API_KEY}" in inference
    assert "api_key_env: AGENT_LLM_API_KEY" in inference
    assert "extra:" in inference
    assert "LCORE_MODEL_API_KEY" not in output
    assert "LCORE_MODEL_BASE_URL" not in output


def test_chart_dependency_is_materialized_without_a_symlink() -> None:
    result = _render()

    assert "found symbolic link" not in result.stderr
    assert not (CHART / "charts" / "lcore").exists()
    assert list((CHART / "charts").glob("lcore-*.tgz"))


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--set", "lcore.mcpServers=null"), "exactly one MCP server"),
        (
            (
                "--set",
                "lcore.mcpServers[0].name=one",
                "--set",
                "lcore.mcpServers[0].url=https://one.test",
                "--set",
                "lcore.mcpServers[1].name=two",
                "--set",
                "lcore.mcpServers[1].url=https://two.test",
            ),
            "exactly one MCP server",
        ),
        (("--set", "agent.authMode=none"), "allowed only when agent.environment=dev"),
    ],
)
def test_invalid_chart_values_fail_render(
    args: tuple[str, ...], message: str
) -> None:
    result = _render(*args)

    assert result.returncode != 0
    assert message in result.stderr


def test_staging_values_use_red_hat_staging_endpoints() -> None:
    output = _rendered(
        "-f", str(CHART / "values-staging.yaml.example")
    )

    assert "https://sso.stage.redhat.com/auth/realms/redhat-external" in output
    assert "https://docs-mcp.stage.api.redhat.com/mcp" in output
    assert "urn:documentation-agent:dynamic-client-registration" in output
    assert "replace-with-model" in output


def test_obsolete_retrieval_and_ui_options_are_absent() -> None:
    output = _rendered()
    lower = output.lower()

    for banned in (
        "byok",
        "okp",
        "inline:",
        "lcore_model_api_key",
        "lcore_model_base_url",
        "lcore.source",
        "ui.enabled",
        "google",
        "gke",
        "marketplace",
    ):
        assert banned not in lower
    assert "rag:" not in output


def test_chart_lint_passes() -> None:
    result = subprocess.run(
        ["helm", "lint", str(CHART)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_rendered_yaml_is_parseable_shape() -> None:
    output = _rendered()

    assert len(re.findall(r"^kind: Deployment$", output, re.MULTILINE)) == 1
    assert len(re.findall(r"^kind: Service$", output, re.MULTILINE)) == 1
    assert len(re.findall(r"^kind: Ingress$", output, re.MULTILINE)) == 1
