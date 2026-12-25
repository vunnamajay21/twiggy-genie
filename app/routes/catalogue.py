"""Restaurant search and menus."""

from typing import Annotated

from fastapi import APIRouter, Query

from app import catalogue
from app.catalogue import Menu, SearchFilters, SearchResults
from app.db import DbSession
from app.security import CurrentUser

router = APIRouter(prefix="/api/restaurants", tags=["catalogue"])


@router.get("")
def search_restaurants(
    filters: Annotated[SearchFilters, Query()], user: CurrentUser, session: DbSession
) -> SearchResults:
    return catalogue.search(session, user, filters)


@router.get("/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user: CurrentUser, session: DbSession) -> Menu:
    return catalogue.get_menu(session, user, restaurant_id)
