"""Preview, place, track and cancel orders.

An order can only be placed with a confirmation id, and only preview_order creates those. The id is
tied to one user, one exact cart and a short time. This lives in code because a prompt is only a
request: a model can be tricked or make a mistake, but it can't invent a row in our database.
"""

import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field
from sqlmodel import Session, delete, select

from app.cart import CartLine, CartView, lock_user, view_cart
from app.config import get_settings
from app.errors import TwiggyError
from app.models import CartItem, Order, OrderItem, OrderPreview, Restaurant, User

CONFIRMATION_MINUTES = 10
HIGH_VALUE_RUPEES = 2000


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


LIFECYCLE = [status for status in OrderStatus if status is not OrderStatus.CANCELLED]
CANCELLABLE = {OrderStatus.PLACED, OrderStatus.ACCEPTED}


class PreviewView(BaseModel):
    confirmation_id: str
    expires_at: datetime
    cart: CartView
    address: str
    needs_high_value_confirmation: bool = Field(
        description=f"True above ₹{HIGH_VALUE_RUPEES}: ask the user a second time"
    )
    next_step: str


class StatusChange(BaseModel):
    status: OrderStatus
    at: datetime


class OrderView(BaseModel):
    order_id: str
    status: OrderStatus
    restaurant_id: str
    restaurant_name: str
    items: list[CartLine]
    total: int
    address: str
    eta_minutes: int
    can_cancel: bool
    history: list[StatusChange]


def status_history(
    placed_at: datetime, cancelled_at: datetime | None, now: datetime
) -> list[StatusChange]:
    """The order simulator.

    Status is worked out from the time since the order was placed. With no background job, nothing
    is lost if the server restarts or sleeps.
    """
    step = timedelta(seconds=get_settings().simulator_step_seconds)
    until = cancelled_at or now
    history = [
        StatusChange(status=status, at=placed_at + step * number)
        for number, status in enumerate(LIFECYCLE)
        if number == 0 or placed_at + step * number <= until
    ]
    if cancelled_at:
        history.append(StatusChange(status=OrderStatus.CANCELLED, at=cancelled_at))
    return history


def view_order(session: Session, order: Order) -> OrderView:
    history = status_history(order.placed_at, order.cancelled_at, datetime.now(UTC))
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.dish_id)
    )
    return OrderView(
        order_id=order.id,
        status=history[-1].status,
        restaurant_id=order.restaurant_id,
        restaurant_name=session.get(Restaurant, order.restaurant_id).name,
        items=[
            CartLine(
                dish_id=item.dish_id,
                name=item.name,
                quantity=item.quantity,
                price=item.price,
                line_total=item.quantity * item.price,
            )
            for item in items
        ],
        total=order.total,
        address=order.address,
        eta_minutes=order.eta_minutes,
        can_cancel=history[-1].status in CANCELLABLE,
        history=history,
    )


def take_snapshot(cart: CartView, user: User) -> dict:
    return {
        "restaurant_id": cart.restaurant.id,
        "address": user.address,
        "total": cart.total,
        "items": [item.model_dump() for item in cart.items],
    }


def orderable_cart(
    session: Session, user: User, exclude_allergens: list[str] | None = None
) -> CartView:
    cart = view_cart(session, user, exclude_allergens)
    if not cart.items:
        raise TwiggyError("cart_empty", "The cart is empty")
    if cart.problems:
        raise TwiggyError("cart_has_problems", "; ".join(cart.problems))
    return cart


def preview_order(
    session: Session,
    user: User,
    exclude_allergens: list[str] | None = None,
    max_total: int | None = None,
) -> PreviewView:
    lock_user(session, user)
    cart = orderable_cart(session, user, exclude_allergens)
    if max_total is not None and cart.total > max_total:
        raise TwiggyError(
            "over_limit",
            f"₹{cart.total} is over the limit of ₹{max_total} for this order. "
            "Offer something cheaper, or ask the user for a new limit.",
        )
    preview = OrderPreview(
        id=f"cnf_{secrets.token_urlsafe(16)}",
        user_id=user.id,
        snapshot=take_snapshot(cart, user),
        expires_at=datetime.now(UTC) + timedelta(minutes=CONFIRMATION_MINUTES),
    )
    session.add(preview)
    session.commit()

    high_value = cart.total > HIGH_VALUE_RUPEES
    next_step = "Show this to the user and wait for a clear yes before calling place_order."
    if high_value:
        next_step += (
            f" The total is above ₹{HIGH_VALUE_RUPEES}, so ask a second time, then call "
            "place_order with confirm_high_value set to true."
        )
    return PreviewView(
        confirmation_id=preview.id,
        expires_at=preview.expires_at,
        cart=cart,
        address=user.address,
        needs_high_value_confirmation=high_value,
        next_step=next_step,
    )


def place_order(
    session: Session, user: User, confirmation_id: str, confirm_high_value: bool = False
) -> OrderView:
    # The lock means two identical requests at once can't both create an order.
    lock_user(session, user)
    preview = session.get(OrderPreview, confirmation_id.strip())
    if preview is None or preview.user_id != user.id:
        raise TwiggyError(
            "invalid_confirmation", "That confirmation id is not valid. Call preview_order first."
        )
    used = session.exec(select(Order).where(Order.confirmation_id == preview.id)).first()
    if used:
        raise TwiggyError(
            "confirmation_used", f"That confirmation id already placed order {used.id}"
        )
    now = datetime.now(UTC)
    if preview.expires_at <= now:
        raise TwiggyError(
            "confirmation_expired", "That confirmation id has expired. Call preview_order again."
        )
    cart = orderable_cart(session, user)
    if take_snapshot(cart, user) != preview.snapshot:
        raise TwiggyError(
            "cart_changed", "The order changed after the preview. Call preview_order again."
        )
    if cart.total > HIGH_VALUE_RUPEES and not confirm_high_value:
        raise TwiggyError(
            "high_value_confirmation_required",
            f"The total is ₹{cart.total}, above ₹{HIGH_VALUE_RUPEES}. Ask the user a second time, "
            "then call place_order with confirm_high_value set to true.",
        )

    order = Order(
        id=f"ORD-{secrets.token_hex(4).upper()}",
        user_id=user.id,
        restaurant_id=cart.restaurant.id,
        confirmation_id=preview.id,
        address=user.address,
        total=cart.total,
        eta_minutes=cart.eta_minutes,
        placed_at=now,
    )
    session.add(order)
    session.flush()  # the order row must exist before its items point at it
    session.add_all(
        OrderItem(order_id=order.id, **item.model_dump(exclude={"line_total"}))
        for item in cart.items
    )
    session.exec(delete(CartItem).where(CartItem.user_id == user.id))
    session.commit()
    return view_order(session, order)


def find_order(session: Session, user: User, order_id: str | None) -> Order:
    """One of this user's orders, or their latest when no id is given."""
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc())
    if order_id:
        query = query.where(Order.id == order_id.strip().upper())
    order = session.exec(query).first()
    if order is None:
        # The same answer for missing orders and other people's, so ids can't be probed.
        raise TwiggyError("order_not_found", "No such order", 404)
    return order


def track_order(session: Session, user: User, order_id: str | None = None) -> OrderView:
    return view_order(session, find_order(session, user, order_id))


def list_orders(session: Session, user: User, limit: int = 20) -> list[OrderView]:
    orders = session.exec(
        select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)
    )
    return [view_order(session, order) for order in orders.all()]


def cancel_order(session: Session, user: User, order_id: str) -> OrderView:
    lock_user(session, user)
    order = find_order(session, user, order_id)
    current = view_order(session, order)
    if not current.can_cancel:
        raise TwiggyError(
            "cannot_cancel", f"Order {order.id} is {current.status} and can't be cancelled"
        )
    order.cancelled_at = datetime.now(UTC)
    session.add(order)
    session.commit()
    return view_order(session, order)
