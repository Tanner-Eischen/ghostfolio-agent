"""Generated source stays inert in the server and runs only in its sandbox."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.tools.code_validator import validate_generated_tool
from src.tools.generated_store import GeneratedToolEntry, GeneratedToolStore
from src.tools.registry import _load_tool_from_entry, register_generated_tool
from src.tools.sandbox import execute_generated_tool

SYNC_CODE = '''from langchain_core.tools import tool
@tool
def double(value: int = 2) -> int:
    """Double a value."""
    return value * 2
'''
ASYNC_CODE = SYNC_CODE.replace("def double", "async def double")


@pytest.mark.parametrize("code", [SYNC_CODE, ASYNC_CODE])
def test_registers_sync_and_async_without_executing_source(tmp_path, code):
    store = GeneratedToolStore(tmp_path)
    # This would fail immediately if registration imported the supplied source.
    with patch("src.tools.registry.get_generated_tool_store", return_value=store):
        success, message = register_generated_tool(
            "double", "Double", code + '\nraise RuntimeError("must not run in API")\n'
        )
    assert success, message
    assert store.get_tool_count() == 1
    tool = _load_tool_from_entry(store.get_tool("double"))
    assert tool.args["value"]["type"] == "integer"


@pytest.mark.parametrize(
    "prefix",
    [
        "import subprocess",
        "import os",
        "import src.utils.config",
        "import unknown_package",
        "from . import private",
    ],
)
def test_forbidden_import_is_an_error(prefix):
    result = validate_generated_tool(prefix + "\n" + SYNC_CODE)
    assert not result.valid
    assert result.errors


def test_multiple_tools_and_core_collision_rejected(tmp_path):
    with patch(
        "src.tools.registry.get_generated_tool_store", return_value=GeneratedToolStore(tmp_path)
    ):
        assert not register_generated_tool(
            "double", "Double", SYNC_CODE + SYNC_CODE.replace("double", "triple")
        )[0]
        assert not register_generated_tool(
            "portfolio_analysis", "Override", SYNC_CODE.replace("double", "portfolio_analysis")
        )[0]


async def test_execution_disabled_never_starts_a_process():
    with (
        patch(
            "src.tools.sandbox.get_settings",
            return_value=SimpleNamespace(generated_tool_execution_enabled=False),
        ),
        patch("src.tools.sandbox.asyncio.create_subprocess_exec", new_callable=AsyncMock) as spawn,
    ):
        with pytest.raises(RuntimeError, match="disabled"):
            await execute_generated_tool(
                GeneratedToolEntry("double", "Double", SYNC_CODE), {"value": 4}
            )
        spawn.assert_not_called()


async def test_sandbox_command_has_no_host_mounts_credentials_or_network(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "MUST_NOT_REACH_CONTAINER")
    process = SimpleNamespace(
        stdin=SimpleNamespace(write=lambda value: None, drain=AsyncMock(), close=lambda: None),
        stdout=asyncio.StreamReader(),
        stderr=asyncio.StreamReader(),
        wait=AsyncMock(return_value=0),
        returncode=0,
    )
    process.stdout.feed_data(b'{"success": true, "result": 8}')
    process.stdout.feed_eof()
    process.stderr.feed_eof()
    cleanup = SimpleNamespace(wait=AsyncMock(return_value=0))
    settings = SimpleNamespace(
        generated_tool_execution_enabled=True,
        generated_tool_image="ghostfolio-generated-tools:local",
    )
    with (
        patch("src.tools.sandbox.get_settings", return_value=settings),
        patch(
            "src.tools.sandbox.asyncio.create_subprocess_exec",
            new_callable=AsyncMock,
            side_effect=[process, cleanup],
        ) as spawn,
    ):
        assert (
            await execute_generated_tool(
                GeneratedToolEntry("double", "Double", SYNC_CODE), {"value": 4}
            )
            == 8
        )
    args = spawn.call_args_list[0].args
    for flag in [
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=256m",
        "--pids-limit=32",
        "--pull=never",
    ]:
        assert flag in args
    assert not any(
        "MUST_NOT" in arg or arg in {"-v", "--volume", "--mount", "--env", "-e"} for arg in args
    )
    assert spawn.call_args_list[1].args[:3] == ("docker", "rm", "-f")


@pytest.mark.parametrize("code", [SYNC_CODE, ASYNC_CODE])
def test_container_runner_protocol_with_safe_fixture_only(code):
    """Exercise the runner protocol, not Docker isolation, with known-safe code."""
    runner = Path(__file__).resolve().parents[2] / "src" / "tools" / "sandbox_runner.py"
    result = subprocess.run(
        [sys.executable, "-I", str(runner)],
        input=json.dumps({"code": code, "name": "double", "arguments": {"value": 4}}),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"success": True, "result": 8}


async def test_proxy_does_not_execute_source_in_process():
    tool = _load_tool_from_entry(GeneratedToolEntry("double", "Double", ASYNC_CODE))
    with patch(
        "src.tools.registry.execute_generated_tool", new_callable=AsyncMock, return_value=8
    ) as execute:
        assert await tool.ainvoke({"value": 4}) == 8
        assert execute.call_args.args[1] == {"value": 4}


@pytest.mark.parametrize("block_stdin", [False, True])
async def test_timeout_kills_client_and_removes_container(block_stdin):
    finished = asyncio.Event()
    process = SimpleNamespace(
        stdin=SimpleNamespace(write=lambda value: None, drain=AsyncMock(), close=lambda: None),
        stdout=asyncio.StreamReader(),
        stderr=asyncio.StreamReader(),
        returncode=None,
    )

    async def wait():
        await finished.wait()
        return process.returncode

    if block_stdin:
        process.stdin.drain = wait

    def kill():
        process.returncode = -9
        finished.set()

    process.wait = wait
    process.kill = kill
    cleanup = SimpleNamespace(wait=AsyncMock(return_value=0))
    settings = SimpleNamespace(
        generated_tool_execution_enabled=True,
        generated_tool_image="ghostfolio-generated-tools:local",
    )
    with (
        patch("src.tools.sandbox.get_settings", return_value=settings),
        patch("src.tools.sandbox.TIMEOUT_SECONDS", 0.01),
        patch(
            "src.tools.sandbox.asyncio.create_subprocess_exec",
            new_callable=AsyncMock,
            side_effect=[process, cleanup],
        ) as spawn,
        pytest.raises(TimeoutError),
    ):
        await execute_generated_tool(GeneratedToolEntry("double", "Double", SYNC_CODE), {})
    assert process.returncode == -9
    assert spawn.call_args_list[1].args[:3] == ("docker", "rm", "-f")


async def test_output_is_bounded():
    from src.tools.sandbox import OUTPUT_LIMIT, _bounded_read

    stream = asyncio.StreamReader()
    stream.feed_data(b"x" * (OUTPUT_LIMIT + 1))
    stream.feed_eof()
    with pytest.raises(ValueError, match="output limit"):
        await _bounded_read(stream)


@pytest.fixture(scope="module")
def available_sandbox_image():
    """Only availability skips integration; container execution failures fail."""
    import os

    from src.utils.config import get_settings

    image = get_settings().generated_tool_image
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        if os.environ.get("REQUIRE_DOCKER_SANDBOX") == "1":
            pytest.fail("Docker sandbox is required for this test run")
        pytest.skip("Docker engine is unavailable")
    if result.returncode:
        if os.environ.get("REQUIRE_DOCKER_SANDBOX") == "1":
            pytest.fail("Prebuilt Docker sandbox image is required for this test run")
        pytest.skip("Docker engine or prebuilt generated-tool image is unavailable")
    return image


@pytest.mark.integration
@pytest.mark.parametrize("code", [SYNC_CODE, ASYNC_CODE])
async def test_actual_docker_sandbox(available_sandbox_image, code):
    settings = SimpleNamespace(
        generated_tool_execution_enabled=True,
        generated_tool_image=available_sandbox_image,
    )
    with patch("src.tools.sandbox.get_settings", return_value=settings):
        assert (
            await execute_generated_tool(GeneratedToolEntry("double", "Double", code), {"value": 4})
            == 8
        )
