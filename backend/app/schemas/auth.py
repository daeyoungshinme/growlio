import uuid

from pydantic import BaseModel, Field


class AccountDeleteRequest(BaseModel):
    password: str = Field(min_length=1)
    # True면 nestlio와 함께 쓰는 Supabase 로그인 계정까지 지운다(plans/191) — 기본은 growlio 데이터만(184 E2)
    delete_login_account: bool = False


class AccountDeleteResponse(BaseModel):
    login_account_deleted: bool


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    needs_password_reset: bool

    model_config = {"from_attributes": True}
