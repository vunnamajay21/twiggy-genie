"""The shape of data coming into and going out of the API."""

from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.models import Diet
from app.normalise import normalise_allergens, normalise_city


def tidy_diet(value: object) -> object:
    """Accept "Non-Veg" as well as "nonveg"."""
    return value.lower().replace("-", "").replace(" ", "") if isinstance(value, str) else value


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Email = Annotated[EmailStr, AfterValidator(str.lower)]
City = Annotated[str, AfterValidator(normalise_city)]
DietChoice = Annotated[Diet, BeforeValidator(tidy_diet)]
AllergenWord = Annotated[str, StringConstraints(max_length=50)]
Allergens = Annotated[list[AllergenWord], Field(max_length=30), AfterValidator(normalise_allergens)]
Budget = Annotated[int, Field(gt=0, le=100_000)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]


class Location(BaseModel):
    lat: Latitude | None = None
    lng: Longitude | None = None

    @model_validator(mode="after")
    def need_both_coordinates(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Send lat and lng together")
        return self


class SignUp(Location):
    email: Email
    password: Annotated[str, Field(min_length=8, max_length=128)]
    name: Text
    city: City
    address: Text
    diet: DietChoice
    allergens: Allergens = []
    default_budget: Budget | None = None


class LogIn(BaseModel):
    email: Email
    password: Annotated[str, Field(max_length=128)]


class ProfileUpdate(Location):
    """Only the fields that are sent get changed."""

    name: Text | None = None
    city: City | None = None
    address: Text | None = None
    diet: DietChoice | None = None
    allergens: Allergens | None = None
    default_budget: Budget | None = None


class EvalProfile(BaseModel):
    diet: DietChoice
    city: City
    allergens: Allergens = []
    budget: Budget | None = None


class Token(BaseModel):
    token: str


class Profile(BaseModel):
    """What a user can see about themselves. The password hash is deliberately left out."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str | None
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: Diet
    allergens: list[str]
    default_budget: int | None
