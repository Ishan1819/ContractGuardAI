from typing import Literal

from pydantic import BaseModel, Field


class ExtractContractTextInput(BaseModel):
    document_path: str = Field(min_length=1, max_length=2000)


class EvidenceItem(BaseModel):
    text: str = Field(min_length=1)
    page: int | None = Field(default=None, ge=1)


class ExtractContractDetailsInput(BaseModel):
    document_path: str = Field(min_length=1, max_length=2000)


class FindClauseInput(BaseModel):
    document_path: str = Field(min_length=1, max_length=2000)
    query: str = Field(min_length=2, max_length=300)
    max_results: int = Field(default=5, ge=1, le=20)


class SearchContractCollectionInput(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    max_results: int = Field(default=50, ge=1, le=100)


class CompareContractVersionsInput(BaseModel):
    contract_id: str = Field(min_length=1, max_length=200)
    old_version_number: int = Field(ge=1)
    new_version_number: int = Field(ge=1)


class ContractDocumentInput(BaseModel):
    document_path: str = Field(min_length=1, max_length=2000)
