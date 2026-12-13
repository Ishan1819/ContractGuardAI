import logging
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from openai import OpenAIError
from pydantic import Field, ValidationError

from .models import (
    CompareContractVersionsInput,
    ExtractContractDetailsInput,
    ExtractContractTextInput,
    FindClauseInput,
    SearchContractCollectionInput,
)
from .pdf_processor import PdfDocumentError
from .services import DocumentAnalysisService


logger = logging.getLogger("contractguard.document_server.tools")


def register_tools(server: MCPServer, service: DocumentAnalysisService) -> None:
    @server.tool(
        name="extract_contract_text",
        description="Validate a PDF and extract its text and page boundaries with PyMuPDF.",
    )
    def extract_contract_text(
        document_path: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict:
        try:
            return {
                "success": True,
                "document": service.extract_contract_text(
                    ExtractContractTextInput(document_path=document_path)
                ),
            }
        except (PdfDocumentError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="extract_contract_details",
        description="Use NVIDIA Nemotron to extract only explicit contract details with evidence.",
    )
    def extract_contract_details(
        document_path: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict:
        try:
            details = service.extract_contract_details(
                ExtractContractDetailsInput(document_path=document_path)
            )
            return {"success": True, "details": details}
        except (PdfDocumentError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc
        except OpenAIError as exc:
            logger.exception("Contract extraction model request failed")
            raise ValueError(
                "Contract extraction model failed "
                f"({type(exc).__name__}); retry the upload."
            ) from exc

    @server.tool(
        name="find_contract_clause",
        description="Find contract clauses matching a query and return page locations.",
    )
    def find_contract_clause(
        document_path: Annotated[str, Field(min_length=1, max_length=2000)],
        query: Annotated[str, Field(min_length=2, max_length=300)],
        max_results: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> dict:
        try:
            return {
                "success": True,
                "result": service.find_contract_clause(
                    FindClauseInput(
                        document_path=document_path,
                        query=query,
                        max_results=max_results,
                    )
                ),
            }
        except (PdfDocumentError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="search_contract_collection",
        description="Search clauses across all saved contract PDFs with page and contract citations.",
    )
    def search_contract_collection(
        query: Annotated[str, Field(min_length=2, max_length=300)],
        max_results: Annotated[int, Field(ge=1, le=100)] = 50,
    ) -> dict:
        try:
            return {
                "success": True,
                "result": service.search_contract_collection(
                    SearchContractCollectionInput(
                        query=query,
                        max_results=max_results,
                    )
                ),
            }
        except (PdfDocumentError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="compare_contract_versions",
        description="Compare two saved contract versions and return evidence-based changes.",
    )
    def compare_contract_versions(
        contract_id: Annotated[str, Field(min_length=1, max_length=200)],
        old_version_number: Annotated[int, Field(ge=1)],
        new_version_number: Annotated[int, Field(ge=1)],
    ) -> dict:
        try:
            result = service.compare_contract_versions(
                CompareContractVersionsInput(
                    contract_id=contract_id,
                    old_version_number=old_version_number,
                    new_version_number=new_version_number,
                )
            )
            return {"success": True, "comparison": result}
        except (LookupError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_contract_document",
        description="Retrieve PDF text and metadata for an existing document path.",
    )
    def get_contract_document(
        document_path: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict:
        try:
            document = service.get_contract_document(document_path)
            return {"success": True, "document": document}
        except (PdfDocumentError, ValidationError, ValueError, OSError) as exc:
            raise ValueError(str(exc)) from exc
