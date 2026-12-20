import re
from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

T = TypeVar("T")
Status = Literal["draft", "published"]
Role = Literal["admin", "editor"]
# "" means no category. The website shows these as filter chips.
NewsCategory = Literal["", "monastery-life", "teachings", "heritage", "projects"]
EventCategory = Literal["", "festival", "prayer", "observance", "study"]


class Paginated(BaseModel, Generic[T]):
    items: list[T]
    total: int


# ---------- Auth & users ----------


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    name: str = ""
    role: Role = "editor"
    password: str = Field(min_length=10)


class UserUpdate(BaseModel):
    name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10)


# ---------- Media ----------


class MediaOut(BaseModel):
    id: int
    filename: str
    mime_type: str
    width: int
    height: int
    size_bytes: int
    alt: str
    alt_bo: str
    source_url: str | None
    created_at: datetime
    url: str  # 1200px WebP — the usual one to display
    urls: dict[str, str]  # sm (400px), md (1200px), lg (2000px), original


class MediaUpdate(BaseModel):
    alt: str | None = None
    alt_bo: str | None = None


# ---------- Content ----------


class ContentIn(BaseModel):
    slug: str | None = None
    title: str = Field(min_length=1, max_length=300)
    title_bo: str = ""
    summary: str = ""
    summary_bo: str = ""
    body: str = ""
    body_bo: str = ""
    status: Status = "draft"
    cover_image_id: int | None = None

    @field_validator("slug")
    @classmethod
    def _blank_slug(cls, v: str | None) -> str | None:
        return (v.strip() or None) if v is not None else None


class ContentOut(BaseModel):
    id: int
    slug: str
    title: str
    title_bo: str
    summary: str
    summary_bo: str
    body: str
    body_bo: str
    status: Status
    cover_image_id: int | None
    cover_image: MediaOut | None
    created_at: datetime
    updated_at: datetime


class UserBrief(BaseModel):
    id: int
    name: str


class EditedBy(BaseModel):
    """Added to admin responses only, so editors' names are not published."""

    updated_by: UserBrief | None = None


class NewsIn(ContentIn):
    published_at: datetime | None = None
    category: NewsCategory = ""
    is_featured: bool = False


class NewsOut(ContentOut):
    published_at: datetime | None
    category: NewsCategory
    is_featured: bool


class EventIn(ContentIn):
    # Give a Gregorian date, a Tibetan lunar date, or both
    start_at: datetime | None = None
    end_at: datetime | None = None
    date_tbc: bool = False
    lunar_month: int | None = Field(default=None, ge=1, le=12)
    lunar_day: int | None = Field(default=None, ge=1, le=30)
    lunar_day_end: int | None = Field(default=None, ge=1, le=30)
    category: EventCategory = ""
    is_featured: bool = False
    location: str = ""
    location_bo: str = ""


class EventOut(ContentOut):
    start_at: datetime | None
    end_at: datetime | None
    date_tbc: bool
    lunar_month: int | None
    lunar_day: int | None
    lunar_day_end: int | None
    category: EventCategory
    is_featured: bool
    location: str
    location_bo: str


class GuideIn(ContentIn):
    position: int | None = None


class GuideOut(ContentOut):
    position: int


class PageIn(ContentIn):
    pass


class PageOut(ContentOut):
    pass


class ProjectIn(ContentIn):
    position: int | None = None
    is_featured: bool = False


class ProjectOut(ContentOut):
    position: int
    is_featured: bool


class NewsAdminOut(NewsOut, EditedBy):
    pass


class EventAdminOut(EventOut, EditedBy):
    pass


class GuideAdminOut(GuideOut, EditedBy):
    pass


class PageAdminOut(PageOut, EditedBy):
    pass


class ProjectAdminOut(ProjectOut, EditedBy):
    pass


class ReorderIn(BaseModel):
    ids: list[int]


# ---------- Contact & donations ----------


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    subject: str = Field(default="", max_length=300)
    message: str = Field(min_length=1, max_length=10_000)
    turnstile_token: str = ""


class ContactOut(BaseModel):
    id: int
    name: str
    email: str
    subject: str
    message: str
    is_read: bool
    created_at: datetime


class ContactUpdate(BaseModel):
    is_read: bool


class DonationOrderIn(BaseModel):
    amount_inr: int = Field(gt=0, le=10_000_000)
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    phone: str = Field(default="", max_length=50)
    pan: str = Field(default="", max_length=20)
    address: str = Field(default="", max_length=2000)
    message: str = Field(default="", max_length=2000)
    project_id: int | None = None  # give to a specific project
    indian_citizen: bool = False  # must be confirmed: foreign donations need FCRA registration
    turnstile_token: str = ""

    @field_validator("pan")
    @classmethod
    def _valid_pan(cls, v: str) -> str:
        v = v.replace(" ", "").upper()
        if v and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", v):
            raise ValueError("PAN must look like ABCDE1234F")
        return v

    @model_validator(mode="after")
    def _address_for_80g(self) -> "DonationOrderIn":
        if self.pan and not self.address.strip():
            raise ValueError("An address is needed with the PAN for an 80G receipt")
        return self


class DonationOrderOut(BaseModel):
    order_id: str
    key_id: str
    amount_paise: int
    currency: str


class DonationVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class DonationOut(BaseModel):
    id: int
    source: str
    razorpay_order_id: str | None
    razorpay_payment_id: str | None
    amount_paise: int
    refunded_paise: int
    currency: str
    donor_name: str
    donor_email: str
    donor_phone: str
    donor_pan: str
    donor_address: str
    indian_citizen: bool
    message: str
    project_id: int | None
    status: str
    created_at: datetime
    paid_at: datetime | None


class DashboardOut(BaseModel):
    news_published: int
    news_drafts: int
    upcoming_events: int
    projects_published: int
    projects_drafts: int
    guide_sections: int
    media_count: int
    unread_messages: int
    donations_paid_count: int | None = None
    donations_paid_total_paise: int | None = None
