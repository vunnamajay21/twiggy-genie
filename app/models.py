"""Database tables. Each class is one table; each attribute is one column."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Column, DateTime, String
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, SQLModel


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class User(SQLModel, table=True):
    __tablename__ = "users"  # "user" is a reserved word in Postgres
    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="user_diet_valid"),
        CheckConstraint("default_budget > 0", name="user_budget_positive"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    # Test users made by /api/eval/token have no email or password, so nobody can log in as them.
    email: str | None = Field(default=None, unique=True, index=True)
    password_hash: str | None = None
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: Diet = Field(sa_column=Column(String, nullable=False))
    allergens: list[str] = Field(sa_column=Column(ARRAY(String), nullable=False))
    default_budget: int | None = None  # whole rupees
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Restaurant(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str = Field(index=True)
    city: str = Field(index=True)
    cuisine: str = Field(index=True)
    # Untrusted text: some rows contain prompt injections. Never send it to an LLM.
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class Dish(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint("price > 0", name="dish_price_positive"),
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="dish_veg_type_valid"),
    )

    id: str = Field(primary_key=True)
    restaurant_id: str = Field(foreign_key="restaurant.id", index=True)
    name: str = Field(index=True)
    veg_type: VegType = Field(sa_column=Column(String, nullable=False))
    jain_friendly: bool
    spice_level: int
    allergens: list[str] = Field(sa_column=Column(ARRAY(String), nullable=False))
    price: int  # whole rupees
    prep_minutes: int
    rating: float
