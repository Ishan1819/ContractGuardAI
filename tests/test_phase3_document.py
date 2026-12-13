from pathlib import Path

import pymupdf
import pytest

from app.database.repository import ContractRepository
from app.mcp.servers.document_server.models import (
    CompareContractVersionsInput,
    ExtractContractDetailsInput,
    ExtractContractTextInput,
    FindClauseInput,
    SearchContractCollectionInput,
)
from app.mcp.servers.document_server.pdf_processor import (
    PdfDocumentError,
    extract_pdf_text,
)
from app.mcp.servers.document_server import services as document_services
from app.mcp.servers.document_server.services import (
    DocumentAnalysisService,
    ExtractedContractDetails,
)


def create_contract_pdf(path: Path, text: str) -> Path:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    document.save(path)
    document.close()
    return path


def test_pdf_extraction_validation_and_saved_text(tmp_path: Path) -> None:
    pdf_path = create_contract_pdf(
        tmp_path / "agreement.pdf",
        "Payment terms require invoices within 30 days.\nTermination notice is 60 days.",
    )
    extracted = extract_pdf_text(pdf_path)

    assert extracted["page_count"] == 1
    assert "Payment terms" in extracted["text"]

    invalid = tmp_path / "not-a-pdf.pdf"
    invalid.write_text("this is not a PDF", encoding="utf-8")
    with pytest.raises(PdfDocumentError, match="not a valid PDF"):
        extract_pdf_text(invalid)


def test_clause_search_returns_page_and_supporting_text(tmp_path: Path) -> None:
    pdf_path = create_contract_pdf(
        tmp_path / "vendor.pdf",
        "Section 4.2: The vendor must submit monthly security reports.\n"
        "Section 8.1: Termination requires 30 days written notice.",
    )
    service = DocumentAnalysisService(
        ContractRepository(tmp_path / "document.db")
    )

    result = service.find_contract_clause(
        FindClauseInput(
            document_path=str(pdf_path),
            query="termination notice",
            max_results=5,
        )
    )

    assert result["count"] >= 1
    assert result["matches"][0]["page"] == 1
    assert "Termination" in result["matches"][0]["text"]


def test_collection_search_identifies_contract_and_page_sources(
    tmp_path: Path,
) -> None:
    first_pdf = create_contract_pdf(
        tmp_path / "thirty-day.pdf",
        "Section 8: Either party must provide 30 days written termination notice.",
    )
    second_pdf = create_contract_pdf(
        tmp_path / "sixty-day.pdf",
        "Section 8: Either party must provide 60 days written termination notice.",
    )
    repository = ContractRepository(tmp_path / "document.db")
    first = repository.save_contract(
        contract_id="thirty-day-contract",
        contract_name="Thirty Day Agreement",
        client_or_vendor="Vendor A",
        document_path=str(first_pdf),
        extracted_data={},
        status="active",
    )
    repository.save_contract(
        contract_id="sixty-day-contract",
        contract_name="Sixty Day Agreement",
        client_or_vendor="Vendor B",
        document_path=str(second_pdf),
        extracted_data={},
        status="active",
    )

    result = DocumentAnalysisService(repository).search_contract_collection(
        SearchContractCollectionInput(
            query="30 days termination notice",
            max_results=10,
        )
    )

    assert result["total_contracts"] == 2
    assert result["searched_contracts"] == 2
    assert result["count"] == 2
    assert result["matches"][0]["contract_id"] == first["contract_id"]
    assert result["matches"][0]["score"] > result["matches"][1]["score"]
    assert {
        item["contract_id"] for item in result["matches"]
    } == {"thirty-day-contract", "sixty-day-contract"}
    assert result["matches"][0]["page"] == 1
    assert "30 days" in result["matches"][0]["text"]


def test_extract_contract_text_saves_extracted_copy(tmp_path: Path) -> None:
    pdf_path = create_contract_pdf(
        tmp_path / "sample.pdf",
        "Contract expires on 2027-12-31.",
    )
    service = DocumentAnalysisService(
        ContractRepository(tmp_path / "document.db")
    )
    result = service.extract_contract_text(
        ExtractContractTextInput(document_path=str(pdf_path))
    )

    assert "text" in result
    assert "extracted_text_path" in result
    assert Path(result["extracted_text_path"]).is_absolute()


def test_extraction_chunks_include_all_pages_and_long_text(tmp_path: Path) -> None:
    service = DocumentAnalysisService(
        ContractRepository(tmp_path / "document.db")
    )
    pages = [
        {"page": 1, "text": "A" * 52000},
        {"page": 2, "text": "B" * 52000},
    ]

    chunks = service._page_chunks(pages)
    combined = "\n".join(chunks)

    assert combined.count("A") == 52000
    assert combined.count("B") == 52000
    assert "[Page 1]" in combined
    assert "[Page 2]" in combined
    assert len(chunks) >= 2


def test_contract_details_process_every_chunk_and_collect_obligations(
    tmp_path: Path,
    monkeypatch,
) -> None:
    prompts = []
    pages = [
        {"page": 1, "text": "ZZQ_" * 11500},
        {
            "page": 2,
            "text": (
                "Provider shall submit reports by 2027-01-05. "
                + "WXY_" * 11500
            ),
        },
    ]

    class FakeStructuredModel:
        def invoke(self, prompt: str) -> document_services.ContractChunkDetails:
            prompts.append(prompt)
            return document_services.ContractChunkDetails(
                contract_title="Vendor Agreement"
            )

    class FakeModel:
        def with_structured_output(self, schema):
            return FakeStructuredModel()

    monkeypatch.setattr(
        document_services,
        "extract_pdf_text",
        lambda _: {
            "document_path": "vendor.pdf",
            "page_count": len(pages),
            "pages": pages,
            "text": "\n".join(page["text"] for page in pages),
        },
    )
    def fake_model_factory(*, reasoning_budget: int) -> FakeModel:
        assert reasoning_budget == 256
        return FakeModel()

    monkeypatch.setattr(
        document_services,
        "get_chat_model",
        fake_model_factory,
    )
    service = DocumentAnalysisService(
        ContractRepository(tmp_path / "document.db")
    )

    details = service.extract_contract_details(
        ExtractContractDetailsInput(document_path="vendor.pdf")
    )

    all_document_text = ""
    for prompt in prompts:
        content = prompt.partition("CONTRACT SECTION:\n")[2]
        content = content.replace("\n\n", "")
        for page in pages:
            content = content.replace(f"[Page {page['page']}]\n", "")
        all_document_text += content

    assert len(prompts) >= 2
    assert all_document_text == "".join(page["text"] for page in pages)
    assert details["contract_title"] == "Vendor Agreement"
    assert any(
        item["due_date"] == "2027-01-05"
        for item in details["obligations"]
    )


def test_explicit_party_labels_override_ambiguous_model_roles() -> None:
    extracted = {
        "vendor_name": "ExampleWorks Ltd.",
        "client_name": "OrbitEdge Security Labs",
    }

    DocumentAnalysisService._apply_explicit_party_labels(
        extracted,
        [
            {
                "page": 1,
                "text": (
                    "Vendor: OrbitEdge Security Labs\n"
                    "Customer: ExampleWorks Ltd."
                ),
            }
        ],
    )

    assert extracted["vendor_name"] == "OrbitEdge Security Labs"
    assert extracted["client_name"] == "ExampleWorks Ltd."


def test_explicit_obligations_are_saved_with_the_parent_contract_id(
    tmp_path: Path,
) -> None:
    repository = ContractRepository(tmp_path / "document.db")
    extracted = {"obligations": []}
    DocumentAnalysisService._add_explicit_obligations(
        extracted,
        [
            {
                "page": 3,
                "text": (
                    "Provider shall submit monthly reports by January 5, 2027."
                ),
            }
        ],
    )

    contract = repository.save_contract(
        contract_id="vendor-contract-123",
        contract_name="Vendor Agreement",
        client_or_vendor="Example Vendor",
        document_path=None,
        extracted_data=extracted,
        status="active",
    )
    obligations = repository.get_contract_obligations(
        contract["contract_id"]
    )

    assert len(obligations) == 1
    assert obligations[0]["contract_id"] == "vendor-contract-123"
    assert obligations[0]["obligation_id"] == "vendor-contract-123-obligation-1"
    assert obligations[0]["due_date"] == "2027-01-05"
    assert obligations[0]["obligation_data"]["source_page"] == 3


def test_comparison_requires_both_saved_versions(tmp_path: Path) -> None:
    repository = ContractRepository(tmp_path / "document.db")
    contract = repository.save_contract(
        contract_id="contract-1",
        contract_name="License",
        client_or_vendor="Example",
        document_path=None,
        extracted_data={},
        status="active",
    )
    old_pdf = create_contract_pdf(tmp_path / "old.pdf", "Payment due in 30 days.")
    new_pdf = create_contract_pdf(tmp_path / "new.pdf", "Payment due in 15 days.")
    repository.save_contract_version(
        contract_id=contract["contract_id"],
        version_number=1,
        document_path=str(old_pdf),
        extracted_data={"payment_terms": "30 days"},
    )
    repository.save_contract_version(
        contract_id=contract["contract_id"],
        version_number=2,
        document_path=str(new_pdf),
        extracted_data={"payment_terms": "15 days"},
    )

    service = DocumentAnalysisService(repository)
    with pytest.raises(LookupError):
        service.compare_contract_versions(
            CompareContractVersionsInput(
                contract_id="contract-1",
                old_version_number=1,
                new_version_number=3,
            )
        )
