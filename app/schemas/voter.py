from typing import Any

from pydantic import BaseModel, Field

class VoterUpdate(BaseModel):
    serial_number: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=255)
    relative_name: str | None = Field(default=None, max_length=255)
    relationship_type: str | None = Field(default=None, pattern="^(father|husband|mother|other)?$")
    house_number_raw: str | None = Field(default=None, max_length=100)
    age: int | None = None
    gender: str | None = Field(default=None, pattern="^(M|F|O)?$")
    epic_number: str | None = Field(default=None, max_length=30)
    status_marker: str | None = Field(default=None, max_length=40)
    correction_reason: str | None = Field(default=None, max_length=500)


class ContractUpdate(BaseModel):
    source: str = Field(default="manual", max_length=20)
    base_m: int | None = Field(default=None, ge=0); base_f: int | None = Field(default=None, ge=0); base_t: int | None = Field(default=None, ge=0); base_total: int | None = Field(default=None, ge=0)
    add_m: int | None = Field(default=None, ge=0); add_f: int | None = Field(default=None, ge=0); add_t: int | None = Field(default=None, ge=0); add_total: int | None = Field(default=None, ge=0)
    del_m: int | None = Field(default=None, ge=0); del_f: int | None = Field(default=None, ge=0); del_t: int | None = Field(default=None, ge=0); del_total: int | None = Field(default=None, ge=0)
    corrections: int | None = Field(default=None, ge=0)
    net_m: int | None = Field(default=None, ge=0); net_f: int | None = Field(default=None, ge=0); net_t: int | None = Field(default=None, ge=0); net_total: int | None = Field(default=None, ge=0)
    confirmed: bool = False


class PageOverride(BaseModel):
    classification: str | None = Field(
        default=None,
        pattern="^(voter|summary|cover|map|correction|non_voter|unknown)$",
    )
    section_type: str | None = Field(
        default=None,
        pattern="^(base|addition|deletion|correction|unknown)$",
    )
    calibration: dict[str, Any] | None = None
