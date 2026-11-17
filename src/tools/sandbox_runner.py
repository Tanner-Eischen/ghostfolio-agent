"""Container entry point. Never import this module into the API process."""

import asyncio
import contextlib
import json
import sys


async def main():
    from langchain_core.tools import BaseTool

    try:
        request = json.loads(sys.stdin.read(65537))
        namespace = {"__name__": "generated_tool"}
        # This process runs only inside the isolated container. Keep tool prints
        # separate from the bounded JSON response protocol.
        with contextlib.redirect_stdout(sys.stderr):
            exec(compile(request["code"], "<generated-tool>", "exec"), namespace)
            candidates = [
                value
                for value in namespace.values()
                if isinstance(value, BaseTool) and value.name == request["name"]
            ]
            if len(candidates) != 1:
                raise ValueError("Expected one tool matching the registered name")
            selected = candidates[0]
            # Invoke the underlying callable so **kwargs templates receive the
            # published top-level fields rather than a synthetic `kwargs` field.
            if selected.coroutine is not None:
                result = await selected.coroutine(**request["arguments"])
            else:
                result = selected.func(**request["arguments"])
        output = {"success": True, "result": result}
        encoded = json.dumps(output, allow_nan=False)
    except Exception as exc:
        encoded = json.dumps({"success": False, "error": str(exc)[:500]})
    if len(encoded.encode()) > 65536:
        encoded = json.dumps({"success": False, "error": "Tool result exceeds output limit"})
    print(encoded)


if __name__ == "__main__":
    asyncio.run(main())
