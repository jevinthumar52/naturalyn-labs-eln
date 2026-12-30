"""Pydantic request validation models."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

PIN_RE = re.compile(r"^\d{4,6}$")
PROJECT_PREFIX_RE = re.compile(r"^[A-Z0-9]{2,10}$")
TARGET_NO_RE = re.compile(r"^\d{1,4}$")
STEP_CODE_RE = re.compile(r"^[A-Z0-9]{1,8}$")


class SetupAdminRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    initials: str = Field(min_length=1, max_length=10)
    pin: str

    @field_validator("initials")
    @classmethod
    def clean_initials(cls, v: str) -> str:
        val = v.strip().upper()
        if not val:
            raise ValueError("Initials are required.")
        return val

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        val = v.strip()
        if not PIN_RE.match(val):
            raise ValueError("PIN must be 4 to 6 digits.")
        return val


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=100)
    pin: str

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        val = v.strip()
        if not PIN_RE.match(val):
            raise ValueError("PIN must be 4 to 6 digits.")
        return val


class UserCreateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    initials: str = Field(min_length=1, max_length=10)
    pin: str
    role: Literal["Chemist", "Admin"] = "Chemist"

    @field_validator("initials")
    @classmethod
    def clean_initials(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: str) -> str:
        val = v.strip()
        if not PIN_RE.match(val):
            raise ValueError("PIN must be 4 to 6 digits.")
        return val


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    initials: str | None = Field(default=None, min_length=1, max_length=10)
    pin: str | None = None
    role: Literal["Chemist", "Admin"] | None = None
    is_active: bool | None = None

    @field_validator("initials")
    @classmethod
    def clean_initials(cls, v: str | None) -> str | None:
        return v.strip().upper() if v is not None else None

    @field_validator("pin")
    @classmethod
    def check_pin(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        val = v.strip()
        if not PIN_RE.match(val):
            raise ValueError("PIN must be 4 to 6 digits.")
        return val


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code_prefix: str = Field(min_length=2, max_length=10)
    client_name: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=1000)

    @field_validator("code_prefix")
    @classmethod
    def clean_prefix(cls, v: str) -> str:
        val = v.strip().upper()
        if not PROJECT_PREFIX_RE.match(val):
            raise ValueError("Project Code must be 2-10 uppercase letters or digits (e.g., CHI).")
        return val


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    client_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    status: Literal["Active", "Archived"] | None = None


class ExperimentCreateRequest(BaseModel):
    project_id: int
    exp_type: Literal["T", "INT"]
    target_no: str
    step_code: str
    title: str = Field(default="", max_length=200)

    @field_validator("target_no")
    @classmethod
    def pad_target(cls, v: str) -> str:
        val = v.strip()
        if not TARGET_NO_RE.match(val):
            raise ValueError("Target number must be 1-4 digits (e.g., 1 or 0001).")
        return f"{int(val):04d}"

    @field_validator("step_code")
    @classmethod
    def clean_step(cls, v: str) -> str:
        val = v.strip().upper()
        if not STEP_CODE_RE.match(val):
            raise ValueError("Step code must be 1-8 alphanumeric characters (e.g., A1, B2).")
        return val


class ReagentItem(BaseModel):
    chemical_name: str = ""
    role: str = "Reagent"
    is_limiting: bool = False
    qty_value: float | None = None
    qty_unit: Literal["g", "mg", "kg", "mL", "µL", "uL"] = "g"
    density: float | None = None
    mw: float | None = None
    mmol: float | None = None
    eq: float | None = None
    source_type: Literal["commercial", "internal_exp"] = "commercial"
    source_exp_id: int | None = None
    source_text: str = ""
    calc_mode: Literal["mw", "molarity", "wt_pct", "catalyst_wt"] = "mw"
    conc_value: float | None = None


class TLCSpot(BaseModel):
    id: str | None = None
    lane: Literal["SM", "SM1", "SM2", "Co", "RM", "Co-spot", "Product"]
    rf: float = Field(ge=0.0, le=1.0)
    intensity: Literal["major", "minor", "faint", "streak"] = "major"
    color: str = "#1f2937"
    label: str = ""


class TLCUpdateRequest(BaseModel):
    solvent_system: str = ""
    visualization: str = ""
    spots: list[TLCSpot] = Field(default_factory=list)
    notes: str = ""
    canvas_data_url: str | None = None


class ExperimentUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    status: Literal["In Progress", "Completed", "On Hold", "Failed"] | None = None
    procedure: str | None = None
    observation: str | None = None
    workup: str | None = None
    purification: str | None = None
    output_name: str | None = None
    output_mw: float | None = None
    output_qty_g: float | None = None
    output_qty_unit: Literal["g", "mg", "kg"] | None = None
    output_yield_pct: float | None = None
    nmr_1h: str | None = None
    nmr_13c: str | None = None
    lcms: str | None = None
    mp_bp: str | None = None
    ir_notes: str | None = None
    conclusion: str | None = None
    era_level: Literal["LOW", "HIGH"] | None = None
    era_notes: str | None = Field(default=None, max_length=1000)
    reagents: list[ReagentItem] | None = None
    tlc: TLCUpdateRequest | None = None


class QCReviewRequest(BaseModel):
    qc_status: Literal["Pending Review", "Approved", "Needs Revision"]
    qc_comment: str = Field(default="", max_length=2000)


class ReassignOwnershipRequest(BaseModel):
    new_author_id: int
    reason: str = Field(min_length=3, max_length=500)


class AttachmentUpdateRequest(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    include_in_pdf: bool | None = None
