"""Cart and order endpoints. The rules live in app/cart.py and app/orders.py."""

from fastapi import APIRouter, status
from pydantic import BaseModel

from app import cart, orders
from app.cart import CartView
from app.db import DbSession
from app.orders import OrderView, PreviewView
from app.schemas import Allergens
from app.security import CurrentUser

router = APIRouter(prefix="/api", tags=["cart and orders"])


class AddItem(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_cart: bool = False
    exclude_allergens: Allergens = []


class Quantity(BaseModel):
    quantity: int


class PlaceOrder(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


@router.get("/cart")
def view_cart(user: CurrentUser, session: DbSession) -> CartView:
    return cart.view_cart(session, user)


@router.post("/cart/items")
def add_to_cart(body: AddItem, user: CurrentUser, session: DbSession) -> CartView:
    return cart.add_to_cart(session, user, **body.model_dump())


@router.put("/cart/items/{dish_id}")
def set_quantity(dish_id: str, body: Quantity, user: CurrentUser, session: DbSession) -> CartView:
    return cart.set_quantity(session, user, dish_id, body.quantity)


@router.delete("/cart")
def clear_cart(user: CurrentUser, session: DbSession) -> CartView:
    return cart.clear_cart(session, user)


@router.post("/orders/preview")
def preview_order(user: CurrentUser, session: DbSession) -> PreviewView:
    return orders.preview_order(session, user)


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def place_order(body: PlaceOrder, user: CurrentUser, session: DbSession) -> OrderView:
    return orders.place_order(session, user, **body.model_dump())


@router.get("/orders")
def list_orders(user: CurrentUser, session: DbSession) -> list[OrderView]:
    return orders.list_orders(session, user)


@router.get("/orders/{order_id}")
def track_order(order_id: str, user: CurrentUser, session: DbSession) -> OrderView:
    return orders.track_order(session, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: CurrentUser, session: DbSession) -> OrderView:
    return orders.cancel_order(session, user, order_id)
