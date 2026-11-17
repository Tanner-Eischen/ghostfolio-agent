"""Execute generated tools in an opt-in, resource-limited Docker container.

Source code is never imported or evaluated by the API process. The image must
be built ahead of time; invocations cannot pull images or access host mounts.
"""

import ast
import asyncio
import json
import re
import uuid
from typing import Any

from src.tools.generated_store import GeneratedToolEntry
from src.utils.config import get_settings

OUTPUT_LIMIT = 64 * 1024
TIMEOUT_SECONDS = 15


def tool_input_schema(entry: GeneratedToolEntry) -> dict[str, Any]:
    """Build a basic JSON input schema from syntax, without evaluating code."""
    tree = ast.parse(entry.generated_code)
    functions = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(
            (isinstance(d, ast.Name) and d.id == "tool")
            or (isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id == "tool")
            for d in node.decorator_list
        )
    ]
    if len(functions) != 1:
        raise ValueError("Exactly one top-level @tool function is required")
    function = functions[0]
    if function.args.posonlyargs or function.args.vararg:
        raise ValueError("Generated tools must accept named arguments")
    properties: dict[str, Any] = {}
    required: list[str] = []
    type_names = {
        "str": "string",
        "int": "integer",
        "float": "number",
        "bool": "boolean",
        "list": "array",
        "dict": "object",
    }
    positional = function.args.args
    defaults = [None] * (len(positional) - len(function.args.defaults)) + function.args.defaults
    arguments = list(zip(positional, defaults, strict=True)) + list(
        zip(function.args.kwonlyargs, function.args.kw_defaults, strict=True)
    )
    for argument, default in arguments:
        annotation = argument.annotation
        if isinstance(annotation, ast.Subscript):
            annotation = annotation.value
        name = annotation.id if isinstance(annotation, ast.Name) else "Any"
        field: dict[str, Any] = {"type": type_names[name]} if name in type_names else {}
        if default is None:
            required.append(argument.arg)
        else:
            try:
                field["default"] = ast.literal_eval(default)
            except (ValueError, TypeError) as exc:
                raise ValueError("Tool defaults must be literal values") from exc
        properties[argument.arg] = field
    # Generated templates use **kwargs; supplied metadata supplies their fields.
    if function.args.kwarg:
        for name, parameter in entry.parameters.items():
            if not isinstance(parameter, dict):
                raise ValueError("Parameter metadata must contain objects")
            field = {
                key: parameter[key]
                for key in ("type", "description", "default", "enum", "items")
                if key in parameter
            }
            if field.get("type") not in {
                None,
                "string",
                "integer",
                "number",
                "boolean",
                "array",
                "object",
                "null",
            }:
                raise ValueError(f"Unsupported parameter type for {name}")
            properties[name] = field
            if parameter.get("required", False):
                required.append(name)
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": bool(function.args.kwarg),
    }


async def _bounded_read(stream: asyncio.StreamReader) -> bytes:
    output = bytearray()
    while chunk := await stream.read(4096):
        output.extend(chunk)
        if len(output) > OUTPUT_LIMIT:
            raise ValueError("Generated tool exceeded the output limit")
    return bytes(output)


async def _write_input(stream: asyncio.StreamWriter, payload: bytes) -> None:
    """Send stdin inside the same timeout as startup and output collection."""
    try:
        stream.write(payload)
        await stream.drain()
    finally:
        stream.close()


async def execute_generated_tool(entry: GeneratedToolEntry, arguments: dict[str, Any]) -> Any:
    """Invoke only the prebuilt sandbox image, failing closed if unavailable."""
    settings = get_settings()
    if not settings.generated_tool_execution_enabled:
        raise RuntimeError(
            "Generated tool execution is disabled. Configure the Docker sandbox to enable it."
        )
    image = settings.generated_tool_image
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]*", image):
        raise RuntimeError("Invalid generated-tool sandbox image")
    payload = json.dumps(
        {"code": entry.generated_code, "name": entry.name, "arguments": arguments}
    ).encode()
    if len(payload) > OUTPUT_LIMIT:
        raise ValueError("Generated tool input exceeds the 64 KiB limit")
    container = f"ghostfolio-tool-{uuid.uuid4().hex}"
    command = [
        "docker",
        "run",
        "--rm",
        "--name",
        container,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=256m",
        "--memory-swap=256m",
        "--cpus=0.5",
        "--pids-limit=32",
        "--ulimit",
        "nofile=64:64",
        "--log-driver=none",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
        "-i",
        image,
    ]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise RuntimeError(
            "Docker sandbox is unavailable; generated code was not executed"
        ) from exc
    tasks: list[asyncio.Task] = []
    try:
        tasks = [
            asyncio.create_task(_write_input(process.stdin, payload)),
            asyncio.create_task(_bounded_read(process.stdout)),
            asyncio.create_task(_bounded_read(process.stderr)),
            asyncio.create_task(process.wait()),
        ]
        _, stdout, stderr, returncode = await asyncio.wait_for(
            asyncio.gather(*tasks), TIMEOUT_SECONDS
        )
        if returncode:
            raise RuntimeError(
                "Generated tool sandbox failed: " + stderr.decode(errors="replace")[:500]
            )
        result = json.loads(stdout)
        if not result.get("success"):
            raise RuntimeError(
                "Generated tool failed: " + str(result.get("error", "unknown error"))[:500]
            )
        return result["result"]
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if process.returncode is None:
            process.kill()
            await process.wait()
        # Killing the Docker client alone does not stop the daemon's container.
        try:
            cleanup = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                container,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(cleanup.wait(), timeout=5)
            except TimeoutError:
                cleanup.kill()
                await cleanup.wait()
        except OSError:
            pass
