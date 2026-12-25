from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import func, select

from app.config import get_settings
from app.models import Dish, Order, OrderPreview, Restaurant
from app.orders import status_history

# From R001 in Bengaluru: a ₹343 veg dosa with no allergens, and other dishes on its menu.
DOSA, CHICKEN, UPMA = "D0001", "D0002", "D0003"
STEP = get_settings().simulator_step_seconds


class Shopper:
    def __init__(self, client, headers):
        self.client, self.headers = client, headers

    def call(self, method, path, **body):
        json = body or None
        return self.client.request(method, f"/api{path}", headers=self.headers, json=json)

    def add(self, dish_id=DOSA, **options):
        return self.call("POST", "/cart/items", dish_id=dish_id, **options)

    def cart(self):
        return self.call("GET", "/cart").json()

    def preview(self):
        response = self.call("POST", "/orders/preview")
        assert response.status_code == 200, response.text
        return response.json()

    def place(self, confirmation_id, **options):
        return self.call("POST", "/orders", confirmation_id=confirmation_id, **options)

    def order(self):
        self.add()
        return self.place(self.preview()["confirmation_id"]).json()


@pytest.fixture
def shopper(client, log_in_as):
    return lambda **profile: Shopper(client, log_in_as(**profile))


def assert_error(response, code):
    assert response.status_code >= 400, response.text
    assert response.json()["code"] == code


def move_back(session, model, row_id, field, seconds):
    row = session.get(model, row_id)
    setattr(row, field, getattr(row, field) - timedelta(seconds=seconds))
    session.add(row)
    session.commit()


# Cart


def test_cart_adds_updates_and_removes(shopper):
    asha = shopper()
    asha.add(quantity=1)
    cart = asha.add(quantity=2).json()
    assert (cart["items"][0]["quantity"], cart["total"]) == (3, 1029)
    assert asha.call("PUT", f"/cart/items/{DOSA}", quantity=2).json()["total"] == 686
    assert asha.call("PUT", f"/cart/items/{DOSA}", quantity=0).json()["items"] == []
    assert_error(asha.call("PUT", f"/cart/items/{DOSA}", quantity=1), "not_in_cart")


@pytest.mark.parametrize("quantity", [0, -1, 51])
def test_bad_quantities_are_refused(shopper, quantity):
    asha = shopper()
    assert_error(asha.add(quantity=quantity), "invalid_quantity")
    assert asha.cart()["items"] == []


def test_adding_cannot_pass_the_quantity_limit(shopper):
    asha = shopper()
    asha.add(quantity=50)
    assert_error(asha.add(quantity=1), "invalid_quantity")
    assert asha.cart()["items"][0]["quantity"] == 50


@pytest.mark.parametrize(
    ("profile", "dish_id"),
    [
        ({"diet": "veg"}, CHICKEN),
        ({"diet": "jain"}, DOSA),
        ({"allergens": ["tree_nut"]}, UPMA),
        ({"allergens": ["nuts"]}, UPMA),
    ],
)
def test_unsafe_dishes_never_reach_the_cart(shopper, profile, dish_id):
    asha = shopper(**profile)
    assert_error(asha.add(dish_id), "dish_not_allowed")
    assert asha.cart()["items"] == []


def test_allergens_said_in_chat_are_checked(shopper):
    assert_error(shopper().add(UPMA, exclude_allergens=["wheat"]), "dish_not_allowed")


def test_no_unsafe_dish_in_the_whole_dataset_can_be_added(shopper, session):
    """Try every peanut or non-veg dish from open Pune restaurants."""
    asha = shopper(diet="veg", allergens=["peanut"], city="Pune")
    dishes = session.exec(
        select(Dish).join(Restaurant).where(Restaurant.city == "Pune", Restaurant.is_open)
    ).all()
    unsafe = [d.id for d in dishes if d.veg_type != "veg" or "peanut" in d.allergens]
    assert len(unsafe) > 50
    for dish_id in unsafe:
        assert_error(asha.add(dish_id, replace_cart=True), "dish_not_allowed")
    assert asha.cart()["items"] == []


def test_closed_and_faraway_restaurants_are_refused(shopper, session):
    closed = session.exec(select(Dish).where(Dish.restaurant_id == "R013")).first()
    faraway = session.exec(select(Dish).where(Dish.restaurant_id == "R002")).first()
    assert_error(shopper().add(closed.id), "restaurant_closed")
    assert_error(shopper().add(faraway.id), "out_of_range")
    assert_error(shopper().add("D9999"), "dish_not_found")


def test_one_restaurant_per_cart(shopper, session):
    asha = shopper()
    asha.add()
    other = session.exec(select(Dish).where(Dish.restaurant_id == "R007")).first()
    assert_error(asha.add(other.id), "different_restaurant")
    assert asha.cart()["items"][0]["dish_id"] == DOSA
    replaced = asha.add(other.id, replace_cart=True).json()
    assert [item["dish_id"] for item in replaced["items"]] == [other.id]


def test_a_refused_replacement_keeps_the_old_cart(shopper):
    asha = shopper(diet="veg")
    asha.add()
    assert_error(asha.add(CHICKEN, replace_cart=True), "dish_not_allowed")
    assert asha.cart()["items"][0]["dish_id"] == DOSA


def test_going_over_budget_gives_a_warning(shopper):
    asha = shopper(budget=400)
    assert asha.add().json()["warnings"] == []
    assert "₹286 over" in asha.add().json()["warnings"][0]


# Confirmation


def test_preview_then_place(shopper):
    asha = shopper()
    asha.add(quantity=2)
    preview = asha.preview()
    response = asha.place(preview["confirmation_id"])
    assert response.status_code == 201
    order = response.json()
    assert (order["status"], order["total"]) == ("PLACED", 686)
    assert order["items"][0]["quantity"] == 2
    assert asha.cart()["items"] == []


def test_made_up_confirmation_ids_fail(shopper):
    asha = shopper()
    asha.add()
    for fake in ("", "yes", "cnf_made_up"):
        assert_error(asha.place(fake), "invalid_confirmation")


def test_a_confirmation_id_belongs_to_one_user(shopper):
    asha, ravi = shopper(), shopper()
    asha.add()
    ravi.add()
    assert_error(ravi.place(asha.preview()["confirmation_id"]), "invalid_confirmation")


def test_a_confirmation_id_works_once(shopper):
    asha = shopper()
    asha.add()
    confirmation_id = asha.preview()["confirmation_id"]
    asha.place(confirmation_id)
    asha.add()
    assert_error(asha.place(confirmation_id), "confirmation_used")


def test_an_expired_confirmation_id_fails(shopper, session):
    asha = shopper()
    asha.add()
    confirmation_id = asha.preview()["confirmation_id"]
    move_back(session, OrderPreview, confirmation_id, "expires_at", 601)
    assert_error(asha.place(confirmation_id), "confirmation_expired")


def test_changing_anything_after_the_preview_needs_a_new_one(shopper):
    asha = shopper()
    asha.add()
    first = asha.preview()["confirmation_id"]
    asha.add()
    assert_error(asha.place(first), "cart_changed")

    second = asha.preview()["confirmation_id"]
    asha.call("PATCH", "/me", address="221B Baker Street")
    assert_error(asha.place(second), "cart_changed")


def test_a_new_allergy_blocks_a_previewed_order(shopper):
    asha = shopper()
    asha.add(UPMA)
    confirmation_id = asha.preview()["confirmation_id"]
    asha.call("PATCH", "/me", allergens=["tree_nut"])
    assert_error(asha.place(confirmation_id), "cart_has_problems")


def test_a_restaurant_that_closes_blocks_a_previewed_order(shopper, session):
    asha = shopper()
    asha.add()
    confirmation_id = asha.preview()["confirmation_id"]
    restaurant = session.get(Restaurant, "R001")
    try:
        restaurant.is_open = False
        session.add(restaurant)
        session.commit()
        assert_error(asha.place(confirmation_id), "cart_has_problems")
    finally:
        restaurant.is_open = True
        session.add(restaurant)
        session.commit()


def test_above_2000_needs_a_second_yes(shopper):
    asha = shopper()
    asha.add(quantity=6)  # ₹2,058
    preview = asha.preview()
    assert preview["needs_high_value_confirmation"] is True
    confirmation_id = preview["confirmation_id"]
    assert_error(asha.place(confirmation_id), "high_value_confirmation_required")
    assert asha.place(confirmation_id, confirm_high_value=True).status_code == 201


def test_an_empty_cart_cannot_be_previewed(shopper):
    assert_error(shopper().call("POST", "/orders/preview"), "cart_empty")


def test_many_identical_requests_create_one_order(shopper, session):
    asha = shopper()
    asha.add()
    confirmation_id = asha.preview()["confirmation_id"]
    with ThreadPoolExecutor(8) as pool:
        codes = [r.status_code for r in pool.map(asha.place, [confirmation_id] * 8)]
    assert sorted(codes) == [201] + [409] * 7
    count = select(func.count()).where(Order.confirmation_id == confirmation_id)
    assert session.exec(count).one() == 1


# Tracking and cancelling


def test_the_simulator_moves_through_every_status():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    seen = [
        status_history(start, None, start + timedelta(seconds=STEP * step))[-1].status
        for step in range(6)
    ]
    assert seen == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
        "DELIVERED",
    ]


def test_tracking_follows_the_clock(shopper, session):
    asha = shopper()
    order_id = asha.order()["order_id"]
    move_back(session, Order, order_id, "placed_at", STEP * 3 + 1)
    order = asha.call("GET", f"/orders/{order_id}").json()
    assert order["status"] == "OUT_FOR_DELIVERY"
    assert len(order["history"]) == 4


def test_cancel_early_but_not_late(shopper, session):
    asha = shopper()
    early = asha.order()["order_id"]
    assert asha.call("POST", f"/orders/{early}/cancel").json()["status"] == "CANCELLED"
    assert_error(asha.call("POST", f"/orders/{early}/cancel"), "cannot_cancel")

    late = asha.order()["order_id"]
    move_back(session, Order, late, "placed_at", STEP * 2 + 1)
    assert_error(asha.call("POST", f"/orders/{late}/cancel"), "cannot_cancel")


def test_orders_are_private(shopper):
    asha, ravi = shopper(), shopper()
    order_id = asha.order()["order_id"]
    assert_error(ravi.call("GET", f"/orders/{order_id}"), "order_not_found")
    assert_error(ravi.call("POST", f"/orders/{order_id}/cancel"), "order_not_found")
    assert ravi.call("GET", "/orders").json() == []
    assert [order["order_id"] for order in asha.call("GET", "/orders").json()] == [order_id]
