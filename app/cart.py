"""The user's cart. Every change is checked against their diet and allergens."""

from pydantic import BaseModel, Field
from sqlmodel import Session, delete, select

from app.catalogue import (
    RestaurantView,
    find_restaurant,
    order_problem,
    travel_time,
    view_restaurant,
)
from app.errors import TwiggyError
from app.models import CartItem, Diet, Dish, Restaurant, User
from app.safety import allergen_warning, blocked_reason

MAX_QUANTITY = 50


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    price: int
    line_total: int


class CartView(BaseModel):
    restaurant: RestaurantView | None
    items: list[CartLine]
    total: int = Field(description="Rupees. There are no extra fees.")
    eta_minutes: int | None
    problems: list[str] = Field(description="Must be fixed before ordering")
    warnings: list[str] = Field(description="Tell the user about these")


def lock_user(session: Session, user: User) -> None:
    """Make one user's cart and order changes happen one at a time, with a fresh profile."""
    session.exec(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def cart_rows(session: Session, user: User) -> list[tuple[CartItem, Dish]]:
    return session.exec(
        select(CartItem, Dish).join(Dish).where(CartItem.user_id == user.id).order_by(Dish.id)
    ).all()


def check_quantity(quantity: int, lowest: int) -> None:
    if not lowest <= quantity <= MAX_QUANTITY:
        message = f"Quantity must be between {lowest} and {MAX_QUANTITY}"
        raise TwiggyError("invalid_quantity", message, 422)


def view_cart(session: Session, user: User, exclude_allergens: list[str] | None = None) -> CartView:
    allergens = sorted({*user.allergens, *(exclude_allergens or [])})
    rows = cart_rows(session, user)
    if not rows:
        return CartView(
            restaurant=None, items=[], total=0, eta_minutes=None, problems=[], warnings=[]
        )
    restaurant = session.get(Restaurant, rows[0][1].restaurant_id)
    travel = travel_time(restaurant, user)
    total = sum(item.quantity * dish.price for item, dish in rows)

    # Checked again on every view: the profile or the restaurant may have changed since.
    problems = [
        f"{dish.name}: {reason}"
        for _, dish in rows
        if (reason := blocked_reason(dish, Diet(user.diet), allergens))
    ]
    if problem := order_problem(restaurant, user):
        problems.append(problem.message)

    warnings = []
    if user.default_budget and total > user.default_budget:
        over = total - user.default_budget
        warnings.append(f"₹{over} over the user's usual budget of ₹{user.default_budget}")
    if warning := allergen_warning(allergens):
        warnings.append(warning)

    return CartView(
        restaurant=view_restaurant(restaurant),
        items=[
            CartLine(
                dish_id=dish.id,
                name=dish.name,
                quantity=item.quantity,
                price=dish.price,
                line_total=item.quantity * dish.price,
            )
            for item, dish in rows
        ],
        total=total,
        eta_minutes=None if travel is None else travel + max(d.prep_minutes for _, d in rows),
        problems=problems,
        warnings=warnings,
    )


def add_to_cart(
    session: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
    exclude_allergens: list[str] | None = None,
) -> CartView:
    check_quantity(quantity, lowest=1)
    lock_user(session, user)
    dish = session.get(Dish, dish_id.strip().upper())
    if dish is None:
        raise TwiggyError("dish_not_found", f"No dish with id {dish_id}", 404)

    allergens = sorted({*user.allergens, *(exclude_allergens or [])})
    if reason := blocked_reason(dish, Diet(user.diet), allergens):
        raise TwiggyError("dish_not_allowed", f"{dish.name} was not added. {reason}")
    if problem := order_problem(find_restaurant(session, dish.restaurant_id), user):
        raise problem

    rows = cart_rows(session, user)
    if replace_cart:
        session.exec(delete(CartItem).where(CartItem.user_id == user.id))
        rows = []
    elif rows and rows[0][1].restaurant_id != dish.restaurant_id:
        raise TwiggyError(
            "different_restaurant",
            "The cart has dishes from another restaurant, and an order can only come from one. "
            "Ask the user, then set replace_cart to start a new cart.",
        )

    item = next((item for item, in_cart in rows if in_cart.id == dish.id), None)
    if item:
        check_quantity(item.quantity + quantity, lowest=1)
        item.quantity += quantity
    else:
        item = CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity)
    session.add(item)
    session.commit()
    return view_cart(session, user)


def set_quantity(session: Session, user: User, dish_id: str, quantity: int) -> CartView:
    """Set how many of a dish are in the cart. Zero removes it."""
    check_quantity(quantity, lowest=0)
    lock_user(session, user)
    item = session.get(CartItem, (user.id, dish_id.strip().upper()))
    if item is None:
        raise TwiggyError("not_in_cart", f"{dish_id} is not in the cart", 404)
    if quantity == 0:
        session.delete(item)
    else:
        item.quantity = quantity
        session.add(item)
    session.commit()
    return view_cart(session, user)


def clear_cart(session: Session, user: User) -> CartView:
    lock_user(session, user)
    session.exec(delete(CartItem).where(CartItem.user_id == user.id))
    session.commit()
    return view_cart(session, user)
