import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_MODULE = "app.mcp.servers.contract_server.server"


def test_contract_server_advertises_all_phase2_tools() -> None:
    with tempfile.TemporaryDirectory() as temporary_directory:
        environment = os.environ.copy()
        environment["CONTRACTGUARD_DB_PATH"] = str(
            Path(temporary_directory) / "mcp-test.db"
        )
        actions = [
            (
                "save_contract",
                {
                    "contract_name": "STDIO Test Agreement",
                    "client_or_vendor": "Example Vendor",
                    "extracted_data": {
                        "end_date": "2027-04-30",
                        "renewal_date": "2027-03-30",
                        "obligations": [
                            {
                                "description": "Provide quarterly report",
                                "due_date": "2027-04-01",
                                "status": "pending",
                            }
                        ],
                    },
                },
            ),
            ("list_contracts", {"limit": 10}),
            ("get_upcoming_deadlines", {"within_days": 365}),
            ("get_contract_versions", {"contract_id": "00000000-0000-0000-0000-000000000000"}),
        ]
        subprocess_script = """
import asyncio
import json
import os
import sys
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.servers.contract_server.server"],
        cwd=r"{project_root}",
        env=os.environ.copy(),
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            response = await session.list_tools()
            names = [tool.name for tool in response.tools]
            print(json.dumps({{"tools": names}}))
            saved = await session.call_tool(
                "save_contract",
                {{"contract_name": "STDIO Test Agreement",
                  "client_or_vendor": "Example Vendor"}},
            )
            print(json.dumps(saved.model_dump(mode="json"), default=str))

asyncio.run(main())
""".format(project_root=PROJECT_ROOT)
        result = subprocess.run(
            [sys.executable, "-c", subprocess_script],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    assert result.returncode == 0, result.stderr
    assert all(
        name in result.stdout
        for name in (
            "save_contract",
            "get_contract",
            "delete_contract",
            "list_contracts",
            "get_contract_obligations",
            "get_all_obligations",
            "update_obligation_status",
            "get_upcoming_deadlines",
            "save_contract_version",
            "get_contract_versions",
        )
    )
