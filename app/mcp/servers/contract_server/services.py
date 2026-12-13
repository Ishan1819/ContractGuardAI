from typing import Any

from app.database.repository import ContractRepository

from .models import (
    ListContractsInput,
    SaveContractInput,
    SaveContractVersionInput,
    UpdateObligationStatusInput,
    UpcomingDeadlinesInput,
)


class ContractService:
    def __init__(self, repository: ContractRepository) -> None:
        self.repository = repository

    def save_contract(self, input_data: SaveContractInput) -> dict[str, Any]:
        return self.repository.save_contract(**input_data.model_dump())

    def get_contract(self, contract_id: str) -> dict[str, Any]:
        contract = self.repository.get_contract(contract_id)
        if contract is None:
            raise LookupError(f"Contract {contract_id} was not found")
        return contract

    def delete_contract(self, contract_id: str) -> dict[str, Any]:
        contract = self.repository.delete_contract(contract_id)
        if contract is None:
            raise LookupError(f"Contract {contract_id} was not found")
        return contract

    def list_contracts(self, input_data: ListContractsInput) -> list[dict[str, Any]]:
        return self.repository.list_contracts(**input_data.model_dump())

    def get_contract_obligations(
        self,
        contract_id: str,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        self.get_contract(contract_id)
        return self.repository.get_contract_obligations(
            contract_id,
            status=status,
        )

    def get_all_obligations(
        self,
        *,
        status: str | None = None,
        limit: int = 5000,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return self.repository.get_all_obligations(
            status=status,
            limit=limit,
            offset=offset,
        )

    def update_obligation_status(
        self,
        input_data: UpdateObligationStatusInput,
    ) -> dict[str, Any]:
        obligation = self.repository.update_obligation_status(
            input_data.obligation_id,
            input_data.status,
        )
        if obligation is None:
            raise LookupError(
                f"Obligation {input_data.obligation_id} was not found"
            )
        return obligation

    def get_upcoming_deadlines(
        self,
        input_data: UpcomingDeadlinesInput,
    ) -> list[dict[str, Any]]:
        return self.repository.get_upcoming_deadlines(
            within_days=input_data.within_days,
            include_overdue=input_data.include_overdue,
        )

    def save_contract_version(
        self,
        input_data: SaveContractVersionInput,
    ) -> dict[str, Any]:
        return self.repository.save_contract_version(**input_data.model_dump())

    def get_contract_versions(self, contract_id: str) -> list[dict[str, Any]]:
        return self.repository.get_contract_versions(contract_id)
