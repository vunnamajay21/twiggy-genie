"""The web application. Start with: uv run fastapi dev app/main.py"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import func, select

from app.db import DbSession, create_tables
from app.errors import TwiggyError
from app.mcp_server import mcp, mcp_app
from app.models import Dish, Restaurant
from app.routes import catalogue, chat, orders, users

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_tables()
    # A mounted app's own startup never runs, so the MCP session manager is started here.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(users.router)
app.include_router(catalogue.router)
app.include_router(orders.router)
app.include_router(chat.router)


@app.exception_handler(TwiggyError)
def show_error(_: Request, error: TwiggyError) -> JSONResponse:
    return JSONResponse({"code": error.code, "detail": error.message}, error.status)


@app.get("/health")
def health(session: DbSession) -> dict[str, str | int]:
    """Shows that the API is up and can read the database."""
    return {
        "status": "ok",
        "restaurants": session.exec(select(func.count()).select_from(Restaurant)).one(),
        "dishes": session.exec(select(func.count()).select_from(Dish)).one(),
    }


# Uptime monitors send HEAD, which FastAPI does not add by itself.
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def web_app() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
# Serves /mcp. This matches every remaining path, so it must stay last.
app.mount("/", mcp_app)
