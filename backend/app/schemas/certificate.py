"""数字证书 Schema"""
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, List
from datetime import datetime, date


class CertificateCreate(BaseModel):
    customer_id: Optional[str] = Field(None, description="关联医院客户ID")
    customer_name: Optional[str] = Field(None, max_length=200, description="手动填写的医院名称")
    product_name: str = Field(..., min_length=1, max_length=200, description="软件产品名称")
    product_code: Optional[str] = Field(None, max_length=50, description="下游产品代码")
    machine_binding: Optional[str] = Field(None, max_length=20, description="绑定方式：None/none=不绑定，strict=严格绑定")
    machine_codes: List[str] = Field(default_factory=list, description="机器码列表，strict 时必填")
    start_date: date = Field(..., description="有效期开始")
    duration_months: int = Field(12, ge=3, le=36, description="有效期月数")
    is_permanent: bool = Field(False, description="是否永久有效")

    @field_validator("product_name")
    @classmethod
    def normalize_product_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("软件产品名称不能为空")
        return value

    @model_validator(mode="after")
    def validate_customer_source(self):
        self.customer_id = self.customer_id.strip() if self.customer_id else None
        self.customer_name = self.customer_name.strip() if self.customer_name else None
        if not self.customer_id and not self.customer_name:
            raise ValueError("请选择关联客户或手动填写医院名称")
        return self


class CertificateUpdate(BaseModel):
    product_name: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class CertificateReject(BaseModel):
    reason: str = Field(..., min_length=1, description="驳回原因")


class CertificateResponse(BaseModel):
    id: str
    cert_serial: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: Optional[str] = ""
    product_name: str
    product_code: Optional[str] = None
    start_date: date
    end_date: date
    is_permanent: bool = False
    status: str
    applicant_id: str
    applicant_name: Optional[str] = ""
    approver_id: Optional[str] = None
    approver_name: Optional[str] = None
    final_approver_id: Optional[str] = None
    final_approver_name: Optional[str] = None
    reject_reason: Optional[str] = None
    issued_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    license_version: Optional[int] = None
    signing_key_fingerprint: Optional[str] = None
    can_approve: bool = False
    can_final_approve: bool = False
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CertificateListResponse(BaseModel):
    total: int
    items: List[CertificateResponse]


class SigningKeyStatus(BaseModel):
    configured: bool = False
    id: Optional[str] = None
    name: Optional[str] = None
    algorithm: Optional[str] = None
    fingerprint: Optional[str] = None
    imported_at: Optional[datetime] = None


class CertificateStatsItem(BaseModel):
    id: str
    customer_name: str = ""
    product_name: str
    end_date: str
    days_remaining: int = 0
    days_overdue: int = 0


class CertificateStats(BaseModel):
    active_count: int = 0
    expiring_soon_count: int = 0
    expired_count: int = 0
    expiring_soon_items: List[CertificateStatsItem] = []
    expired_items: List[CertificateStatsItem] = []


class CertificateProduct(BaseModel):
    name: str
    code: Optional[str] = None
