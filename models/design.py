from enum import StrEnum
from pydantic import BaseModel, Field


class XppObjectType(StrEnum):
    TABLE = "Table"
    TABLE_EXTENSION = "TableExtension"
    FORM = "Form"
    FORM_EXTENSION = "FormExtension"
    CLASS = "Class"
    QUERY = "Query"
    DATA_ENTITY = "DataEntity"
    DATA_ENTITY_EXTENSION = "DataEntityExtension"
    ENUM = "Enum"
    ENUM_EXTENSION = "EnumExtension"
    EDT = "ExtendedDataType"
    SECURITY_PRIVILEGE = "SecurityPrivilege"
    SECURITY_DUTY = "SecurityDuty"
    SECURITY_ROLE = "SecurityRole"
    MENU_ITEM_DISPLAY = "MenuItemDisplay"
    MENU_ITEM_ACTION = "MenuItemAction"
    WORKFLOW = "Workflow"
    REPORT = "SsrsReport"


class FitGapStatus(StrEnum):
    FIT = "Fit"           # Standard D365 handles it
    GAP = "Gap"           # Custom development required
    CONFIG = "Config"     # Configuration/setup required
    ISV = "ISV"           # Third-party ISV solution


class FitGapItem(BaseModel):
    requirement: str
    status: FitGapStatus
    standard_feature: str = ""
    gap_description: str = ""
    effort_estimate_days: float = 0.0
    notes: str = ""


class XppField(BaseModel):
    name: str
    edt: str = "str"
    label: str = ""
    mandatory: bool = False
    allow_edit: bool = True


class XppObject(BaseModel):
    name: str
    type: XppObjectType
    model: str = ""
    description: str = ""
    fields: list[XppField] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    extends: str = ""
    implements: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)


class ArchitectureDesign(BaseModel):
    summary: str
    fit_gap: list[FitGapItem] = Field(default_factory=list)
    objects_to_create: list[XppObject] = Field(default_factory=list)
    objects_to_extend: list[XppObject] = Field(default_factory=list)
    objects_to_modify: list[XppObject] = Field(default_factory=list)
    implementation_steps: list[str] = Field(default_factory=list)
    test_scenarios: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    approved: bool = False
    approval_notes: str = ""

    @property
    def total_effort_days(self) -> float:
        return sum(item.effort_estimate_days for item in self.fit_gap if item.status == FitGapStatus.GAP)
