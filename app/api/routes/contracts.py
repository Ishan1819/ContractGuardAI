import logging
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.api.tool_response import (
    payload_from_tool_result as _payload,
    tool_error_message as _tool_error,
)


router = APIRouter(prefix="/contracts", tags=["contracts"])
PROJECT_ROOT = Path(__file__).resolve().parents[3]
logger = logging.getLogger("contractguard.api.contracts")
PDF_INPUT_ERRORS = (
    "PDF document was not found",
    "PDF exceeds the 25 MB size limit",
    "File is not a valid PDF",
    "Encrypted PDF documents are not supported",
    "PDF contains no pages",
    "PDF contains no extractable text",
)


def _discard_failed_upload(document_path: Path) -> str:
    try:
        document_path.unlink()
    except FileNotFoundError:
        return ""
    except OSError:
        logger.exception("Could not remove a failed contract upload")
        return " The uploaded copy could not be removed from storage."
    return ""


class AssistantRequest(BaseModel):
    request: str = Field(min_length=2, max_length=5000)
    mode: Literal["single_contract", "all_contracts"] | None = None
    contract_id: str | None = None
    document_path: str | None = None
    query: str | None = None
    within_days: int = Field(default=60, ge=0, le=3650)
    email_approved: bool = False
    prior_assistant_answer: str | None = Field(default=None, max_length=50000)
    prior_assistant_question: str | None = Field(default=None, max_length=5000)


class ContractDeletionRequest(BaseModel):
    approved: bool


@router.post("/upload")
async def upload_contract(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="A PDF filename is required")
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF uploads are supported")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF exceeds 25 MB")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF file")

    contracts_dir = PROJECT_ROOT / "storage" / "contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    document_path = contracts_dir / f"{uuid4().hex}_{safe_name}"
    try:
        document_path.write_bytes(data)
    except OSError as exc:
        logger.exception("Could not save uploaded contract PDF")
        raise HTTPException(
            status_code=500,
            detail="Could not save the uploaded PDF to contract storage",
        ) from exc

    manager = request.app.state.mcp_manager
    extracted = await manager.call_tool(
        "document",
        "extract_contract_details",
        {"document_path": str(document_path)},
    )
    if extracted["is_error"]:
        detail = _tool_error(extracted, "Document MCP reported an extraction error")
        logger.error("Contract extraction failed: %s", detail)
        cleanup_warning = _discard_failed_upload(document_path)
        status_code = (
            422
            if any(error in detail for error in PDF_INPUT_ERRORS)
            else 502
        )
        raise HTTPException(
            status_code=status_code,
            detail=f"Contract extraction failed: {detail}{cleanup_warning}",
        )
    details = _payload(extracted)

    contract_name = details.get("contract_title") or Path(file.filename).stem
    saved = await manager.call_tool(
        "contract",
        "save_contract",
        {
            "contract_name": contract_name,
            "client_or_vendor": (
                details.get("vendor_name")
                or details.get("client_or_vendor")
                or details.get("client_name")
            ),
            "document_path": str(document_path),
            "extracted_data": details,
            "status": "active",
        },
    )
    if saved["is_error"]:
        detail = _tool_error(saved, "Contract MCP reported a save error")
        logger.error("Contract save failed: %s", detail)
        cleanup_warning = _discard_failed_upload(document_path)
        raise HTTPException(
            status_code=422,
            detail=f"Contract could not be saved: {detail}{cleanup_warning}",
        )
    saved_payload = _payload(saved)
    return {
        "contract": saved_payload.get("contract"),
        "document_path": str(document_path),
        "details": details,
    }


@router.get("")
async def list_contracts(
    request: Request,
    status: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    contracts: list[dict[str, Any]] = []
    offset = 0
    while True:
        result = await request.app.state.mcp_manager.call_tool(
            "contract",
            "list_contracts",
            {
                "status": status,
                "search": search,
                "limit": 500,
                "offset": offset,
            },
        )
        if result["is_error"]:
            raise HTTPException(
                status_code=502,
                detail=_tool_error(result, "Contract MCP tool failed"),
            )
        page = _payload(result).get("contracts", [])
        contracts.extend(page)
        if len(page) < 500:
            break
        offset += len(page)
    return {"count": len(contracts), "contracts": contracts}


@router.get("/{contract_id}")
async def get_contract(request: Request, contract_id: str) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "contract",
        "get_contract",
        {"contract_id": contract_id},
    )
    if result["is_error"]:
        raise HTTPException(status_code=404, detail="Contract not found")
    return _payload(result)


@router.delete("/{contract_id}")
async def delete_contract(
    request: Request,
    contract_id: str,
    payload: ContractDeletionRequest,
) -> dict[str, Any]:
    if not payload.approved:
        raise HTTPException(
            status_code=403,
            detail="Human approval is required before deleting a contract",
        )

    manager = request.app.state.mcp_manager
    existing_result = await manager.call_tool(
        "contract",
        "get_contract",
        {"contract_id": contract_id},
    )
    if existing_result["is_error"]:
        raise HTTPException(status_code=404, detail="Contract not found")
    contract = _payload(existing_result).get("contract")
    if not isinstance(contract, dict):
        raise HTTPException(status_code=404, detail="Contract not found")

    pdf_path = None
    document_path = contract.get("document_path")
    if document_path:
        candidate = Path(document_path)
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        try:
            resolved_path = candidate.resolve()
            storage_path = (PROJECT_ROOT / "storage" / "contracts").resolve()
            resolved_path.relative_to(storage_path)
        except (OSError, ValueError):
            raise HTTPException(
                status_code=409,
                detail=(
                    "The linked PDF is outside managed contract storage; "
                    "the contract was not deleted."
                ),
            ) from None
        if resolved_path == storage_path:
            raise HTTPException(
                status_code=409,
                detail="The linked PDF path is not a file; the contract was not deleted.",
            )
        pdf_path = resolved_path

    deleted = await manager.call_tool(
        "contract",
        "delete_contract",
        {"contract_id": contract_id, "approved": True},
    )
    if deleted["is_error"]:
        raise HTTPException(
            status_code=502,
            detail=_tool_error(deleted, "Contract could not be deleted"),
        )

    warnings: list[str] = []
    pdf_deleted = False
    if pdf_path is None:
        warnings.append("No linked PDF was found for this contract.")
    else:
        try:
            if pdf_path.is_file():
                pdf_path.unlink()
                pdf_deleted = True
            else:
                warnings.append("The linked PDF was already missing from storage.")
            extracted_path = (
                PROJECT_ROOT
                / "storage"
                / "extracted_text"
                / f"{pdf_path.stem}.txt"
            )
            if extracted_path.is_file():
                extracted_path.unlink()
        except OSError:
            logger.exception(
                "Contract %s was deleted but its stored files could not be fully removed",
                contract_id,
            )
            warnings.append(
                "The contract was deleted, but a stored PDF or extracted-text "
                "file could not be removed."
            )

    return {
        "deleted": True,
        "contract_id": contract_id,
        "pdf_deleted": pdf_deleted,
        "warnings": warnings,
    }


@router.post("/{contract_id}/reextract")
async def reextract_contract(
    request: Request,
    contract_id: str,
) -> dict[str, Any]:
    manager = request.app.state.mcp_manager
    existing_result = await manager.call_tool(
        "contract",
        "get_contract",
        {"contract_id": contract_id},
    )
    if existing_result["is_error"]:
        raise HTTPException(status_code=404, detail="Contract not found")
    existing = _payload(existing_result).get("contract")
    if not isinstance(existing, dict):
        raise HTTPException(status_code=404, detail="Contract not found")

    document_path = existing.get("document_path")
    if not document_path:
        raise HTTPException(
            status_code=422,
            detail="This contract has no saved PDF path to re-extract",
        )

    extracted = await manager.call_tool(
        "document",
        "extract_contract_details",
        {"document_path": document_path},
    )
    if extracted["is_error"]:
        detail = _tool_error(extracted, "Document MCP reported an extraction error")
        raise HTTPException(
            status_code=422,
            detail=f"Contract extraction failed: {detail}",
        )
    details = _payload(extracted)
    saved = await manager.call_tool(
        "contract",
        "save_contract",
        {
            "contract_id": contract_id,
            "contract_name": (
                details.get("contract_title") or existing["contract_name"]
            ),
            "client_or_vendor": (
                details.get("vendor_name")
                or details.get("client_or_vendor")
                or details.get("client_name")
                or existing.get("client_or_vendor")
            ),
            "document_path": document_path,
            "extracted_data": details,
            "status": existing.get("status", "active"),
        },
    )
    if saved["is_error"]:
        detail = _tool_error(saved, "Contract MCP reported a save error")
        raise HTTPException(
            status_code=422,
            detail=f"Contract could not be saved: {detail}",
        )
    return {
        "contract": _payload(saved).get("contract"),
        "document_path": document_path,
        "details": details,
    }


@router.post("/assistant")
async def assistant(request: Request, payload: AssistantRequest) -> dict[str, Any]:
    mode = payload.mode
    if mode is None:
        mode = (
            "single_contract"
            if payload.contract_id
            else "all_contracts" if not payload.document_path else None
        )

    selected_contract = None
    document_path = payload.document_path if mode is None else None
    contract_id = payload.contract_id
    if mode == "single_contract":
        if not contract_id:
            raise HTTPException(
                status_code=422,
                detail="contract_id is required in single-contract mode",
            )
        contract_result = await request.app.state.mcp_manager.call_tool(
            "contract",
            "get_contract",
            {"contract_id": contract_id},
        )
        if contract_result["is_error"]:
            raise HTTPException(status_code=404, detail="Selected contract not found")
        selected_contract = _payload(contract_result).get("contract")
        if not isinstance(selected_contract, dict):
            raise HTTPException(status_code=404, detail="Selected contract not found")
        document_path = selected_contract.get("document_path")
        if not document_path:
            raise HTTPException(
                status_code=422,
                detail="Selected contract has no linked PDF document",
            )
    elif mode == "all_contracts":
        contract_id = None

    state = {
        "request": payload.request,
        "contract_id": contract_id,
        "document_path": document_path,
        "query": payload.query or payload.request,
        "within_days": payload.within_days,
        "email_approved": payload.email_approved,
        "prior_assistant_answer": payload.prior_assistant_answer,
        "prior_assistant_question": payload.prior_assistant_question,
    }
    if mode:
        state["mode"] = mode
    if selected_contract:
        state["selected_contract"] = selected_contract

    result = await request.app.state.orchestrator.run(state)
    return dict(result)
