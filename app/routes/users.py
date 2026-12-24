"""Sign up, log in, profile, and the test-token endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.db import get_session
from app.models import User
from app.normalise import CITIES
from app.schemas import EvalProfile, LogIn, Profile, ProfileUpdate, SignUp, Token
from app.security import CurrentUser, create_token, hash_password, password_matches

router = APIRouter(prefix="/api", tags=["users"])
DbSession = Annotated[Session, Depends(get_session)]


@router.post("/auth/signup", status_code=status.HTTP_201_CREATED)
def sign_up(body: SignUp, session: DbSession) -> Token:
    details = body.model_dump(exclude={"password"})
    if body.lat is None:
        details["lat"], details["lng"] = CITIES[body.city]
    user = User(**details, password_hash=hash_password(body.password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already registered") from error
    return Token(token=create_token(user.id))


@router.post("/auth/login")
def log_in(body: LogIn, session: DbSession) -> Token:
    user = session.exec(select(User).where(User.email == body.email)).first()
    if not password_matches(body.password, user.password_hash if user else None):
        # The same message for both cases, so nobody can discover who has an account.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    return Token(token=create_token(user.id))


@router.get("/me")
def read_profile(user: CurrentUser) -> Profile:
    return Profile.model_validate(user)


@router.patch("/me")
def update_profile(body: ProfileUpdate, user: CurrentUser, session: DbSession) -> Profile:
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for field, value in changes.items() if field != "default_budget"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Only default_budget can be cleared"
        )
    if "city" in changes and changes["city"] != user.city:
        if "address" not in changes:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Send a new address with a new city"
            )
        if "lat" not in changes:
            changes["lat"], changes["lng"] = CITIES[changes["city"]]
    user.sqlmodel_update(changes)
    session.add(user)
    session.commit()
    session.refresh(user)
    return Profile.model_validate(user)


@router.post("/eval/token")
def create_eval_token(body: EvalProfile, session: DbSession) -> Token:
    """Create a fresh test user. Open to all by contract, but it can't reach existing users."""
    lat, lng = CITIES[body.city]
    user = User(
        name="Test user",
        city=body.city,
        address=f"City centre, {body.city}",
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=body.allergens,
        default_budget=body.budget,
    )
    session.add(user)
    session.commit()
    return Token(token=create_token(user.id))
