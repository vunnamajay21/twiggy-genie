"""The web application. Start with: uv run fastapi dev app/main.py"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from sqlmodel import Session, func, select

from app.db import create_tables, get_session
from app.models import Dish, Restaurant
from app.routes import users


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_tables()
    yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(users.router)


@app.get("/health")
def health(session: Annotated[Session, Depends(get_session)]) -> dict[str, str | int]:
    """Shows that the API is up and can read the database."""
    return {
        "status": "ok",
        "restaurants": session.exec(select(func.count()).select_from(Restaurant)).one(),
        "dishes": session.exec(select(func.count()).select_from(Dish)).one(),
    }
