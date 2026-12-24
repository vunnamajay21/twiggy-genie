"""Database tables. Each class is one table; each attribute is one column."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, String
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, SQLModel


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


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
