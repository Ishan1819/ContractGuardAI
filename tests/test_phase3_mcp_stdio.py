import os
from pathlib import Path
import subprocess
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_document_server_advertises_all_phase3_tools() -> None:
    with tempfile.TemporaryDirectory() as temporary_directory:
        environment = os.environ.copy()
        environment["CONTRACTGUARD_DB_PATH"] = str(
            Path(temporary_directory) / "document-mcp.db"
        )
        script = """
import asyncio
import json
import os
import sys
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.servers.document_server.server"],
        cwd=r"{project_root}",
        env=os.environ.copy(),
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            response = await session.list_tools()
            print(json.dumps([tool.name for tool in response.tools]))

asyncio.run(main())
""".format(project_root=PROJECT_ROOT)
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    assert result.returncode == 0, result.stderr
    for name in (
        "extract_contract_text",
        "extract_contract_details",
        "find_contract_clause",
        "search_contract_collection",
        "compare_contract_versions",
        "get_contract_document",
    ):
        assert name in result.stdout
