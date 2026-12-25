"""What Genie remembers: a short summary of the user's past orders."""

from collections import Counter

from sqlmodel import Session, select

from app.models import Dish, Order, OrderItem, Restaurant, User

ORDERS_TO_REMEMBER = 20


def past_favourites(session: Session, user: User) -> str | None:
    """One line about what this user usually orders, or None if they are new."""
    orders = session.exec(
        select(Order)
        .where(Order.user_id == user.id, Order.cancelled_at.is_(None))
        .order_by(Order.placed_at.desc())
        .limit(ORDERS_TO_REMEMBER)
    ).all()
    if not orders:
        return None
    rows = session.exec(
        select(OrderItem, Dish, Restaurant)
        .join(Dish, OrderItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(OrderItem.order_id.in_([order.id for order in orders]))
        .order_by(Dish.id)
    ).all()
    dishes = Counter(f"{dish.name} ({dish.id}, {place.name})" for _, dish, place in rows)
    cuisines = Counter(place.cuisine for _, _, place in rows)
    spice = sum(dish.spice_level for _, dish, _ in rows) / len(rows)
    return (
        f"{len(orders)} past orders. Most ordered: "
        + ", ".join(f"{name} x{count}" for name, count in dishes.most_common(3))
        + f". Favourite cuisine: {cuisines.most_common(1)[0][0]}"
        + f". Usual spice level: {spice:.0f} of 5"
        + f". Usual spend: ₹{sum(order.total for order in orders) // len(orders)}"
    )
