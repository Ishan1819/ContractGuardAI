from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field, ValidationError

from .models import (
    ContractIdInput,
    ContractIdInput,
    ContractStatus,
    ListContractsInput,
    ObligationStatus,
    SaveContractInput,
    SaveContractVersionInput,
    UpcomingDeadlinesInput,
    UpdateObligationStatusInput,
)
from .services import ContractService


def register_tools(server: MCPServer, service: ContractService) -> None:
    @server.tool(
        name="save_contract",
        description="Create or update a contract record and synchronize obligations found in extracted data.",
    )
    def save_contract(
        contract_name: Annotated[str, Field(min_length=1, max_length=300)],
        contract_id: Annotated[str | None, Field(max_length=200)] = None,
        client_or_vendor: Annotated[str | None, Field(max_length=300)] = None,
        document_path: Annotated[str | None, Field(max_length=2000)] = None,
        extracted_data: dict[str, Any] | None = None,
        status: ContractStatus = "active",
    ) -> dict:
        try:
            input_data = SaveContractInput(
                contract_id=contract_id,
                contract_name=contract_name,
                client_or_vendor=client_or_vendor,
                document_path=document_path,
                extracted_data=extracted_data or {},
                status=status,
            )
            return {"success": True, "contract": service.save_contract(input_data)}
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_contract",
        description="Retrieve one contract by its contract ID.",
    )
    def get_contract(contract_id: Annotated[str, Field(min_length=1, max_length=200)]) -> dict:
        try:
            contract = service.get_contract(contract_id)
            return {"success": True, "contract": contract}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="delete_contract",
        description=(
            "Permanently remove a contract and its obligations after explicit approval. "
            "Linked calendar events and notification history are retained without "
            "the contract link."
        ),
    )
    def delete_contract(
        contract_id: Annotated[str, Field(min_length=1, max_length=200)],
        approved: bool = False,
    ) -> dict:
        if not approved:
            raise ValueError("approved=true is required to delete a contract")
        try:
            ContractIdInput(contract_id=contract_id)
            contract = service.delete_contract(contract_id)
            return {"success": True, "contract": contract}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="list_contracts",
        description="List contracts with optional status and name/vendor search filters.",
    )
    def list_contracts(
        status: ContractStatus | None = None,
        search: Annotated[str | None, Field(max_length=300)] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict:
        try:
            input_data = ListContractsInput(
                status=status,
                search=search,
                limit=limit,
                offset=offset,
            )
            contracts = service.list_contracts(input_data)
            return {"success": True, "count": len(contracts), "contracts": contracts}
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_contract_obligations",
        description="Retrieve obligations for a contract, optionally filtered by status.",
    )
    def get_contract_obligations(
        contract_id: Annotated[str, Field(min_length=1, max_length=200)],
        status: ObligationStatus | None = None,
    ) -> dict:
        try:
            obligations = service.get_contract_obligations(contract_id, status)
            return {
                "success": True,
                "count": len(obligations),
                "obligations": obligations,
            }
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_all_obligations",
        description="List obligations across the contract collection with contract names.",
    )
    def get_all_obligations(
        status: ObligationStatus | None = None,
        limit: Annotated[int, Field(ge=1, le=5000)] = 5000,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict:
        try:
            obligations = service.get_all_obligations(
                status=status,
                limit=limit,
                offset=offset,
            )
            return {
                "success": True,
                "count": len(obligations),
                "obligations": obligations,
            }
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="update_obligation_status",
        description="Update an obligation status.",
    )
    def update_obligation_status(
        obligation_id: Annotated[str, Field(min_length=1, max_length=200)],
        status: ObligationStatus,
    ) -> dict:
        try:
            input_data = UpdateObligationStatusInput(
                obligation_id=obligation_id,
                status=status,
            )
            obligation = service.update_obligation_status(input_data)
            return {"success": True, "obligation": obligation}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_upcoming_deadlines",
        description="Get obligation and active contract dates occurring within a future window.",
    )
    def get_upcoming_deadlines(
        within_days: Annotated[int, Field(ge=0, le=3650)] = 30,
        include_overdue: bool = False,
    ) -> dict:
        try:
            input_data = UpcomingDeadlinesInput(
                within_days=within_days,
                include_overdue=include_overdue,
            )
            deadlines = service.get_upcoming_deadlines(input_data)
            return {
                "success": True,
                "count": len(deadlines),
                "deadlines": deadlines,
            }
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="save_contract_version",
        description="Save a numbered version of an existing contract.",
    )
    def save_contract_version(
        contract_id: Annotated[str, Field(min_length=1, max_length=200)],
        version_number: Annotated[int, Field(ge=1)],
        document_path: Annotated[str | None, Field(max_length=2000)] = None,
        extracted_data: dict[str, Any] | None = None,
    ) -> dict:
        try:
            input_data = SaveContractVersionInput(
                contract_id=contract_id,
                version_number=version_number,
                document_path=document_path,
                extracted_data=extracted_data or {},
            )
            version = service.save_contract_version(input_data)
            return {"success": True, "version": version}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_contract_versions",
        description="Retrieve saved versions for an existing contract.",
    )
    def get_contract_versions(
        contract_id: Annotated[str, Field(min_length=1, max_length=200)],
    ) -> dict:
        try:
            ContractIdInput(contract_id=contract_id)
            versions = service.get_contract_versions(contract_id)
            return {"success": True, "count": len(versions), "versions": versions}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc
