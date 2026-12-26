import json

import pytest
from sqlmodel import select

from app.models import Dish, Restaurant
from app.travel import distance_km, travel_minutes

CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]


@pytest.fixture
def search(client, log_in_as):
    def run(profile=None, **filters):
        headers = log_in_as(**(profile or {}))
        response = client.get("/api/restaurants", headers=headers, params=filters)
        assert response.status_code == 200, response.text
        return response.json()

    return run


def dishes_in(results):
    return [dish for restaurant in results["restaurants"] for dish in restaurant["dishes"]]


def test_distance_between_known_places():
    # Bengaluru to Chennai is about 290 km in a straight line.
    assert distance_km(12.9716, 77.5946, 13.0827, 80.2707) == pytest.approx(290, abs=3)
    assert travel_minutes(12.97, 77.59, 12.97, 77.59) == 0


def test_travel_time_uses_road_distance_and_rounds_up():
    # 0.09 degrees of latitude is 10.007 km; 13.01 km by road at 25 km/h is 31.2 minutes.
    assert travel_minutes(12.0, 77.0, 12.09, 77.0) == 32


def test_eta_is_prep_plus_travel(client, log_in_as, session):
    menu = client.get("/api/restaurants/R001/menu", headers=log_in_as()).json()
    restaurant = session.get(Restaurant, "R001")
    travel = travel_minutes(restaurant.lat, restaurant.lng, 12.9716, 77.5946)
    assert travel > 0
    assert all(dish["eta_minutes"] == dish["prep_minutes"] + travel for dish in menu["dishes"])


def test_every_filter_is_respected(search):
    results = search(
        cuisine="south indian", max_price=300, min_rating=3.5, max_eta_minutes=45, min_spice=3
    )
    assert results["restaurants"]
    for restaurant in results["restaurants"]:
        assert restaurant["cuisine"] == "South Indian"
        assert restaurant["rating"] >= 3.5
    for dish in dishes_in(results):
        assert dish["price"] <= 300
        assert dish["eta_minutes"] <= 45
        assert dish["spice_level"] >= 3


@pytest.mark.parametrize(("sort_by", "field"), [("price", "price"), ("eta", "eta_minutes")])
def test_sorting(search, sort_by, field):
    results = search(sort_by=sort_by, limit=20)
    best = [restaurant["dishes"][0][field] for restaurant in results["restaurants"]]
    assert best == sorted(best)


@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_search_agrees_with_the_raw_data(search, session, city, diet):
    """Count safe dishes a second way, straight from the dataset fields."""
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}}.get(
        diet, {"veg", "egg", "nonveg"}
    )
    rows = session.exec(
        select(Dish).join(Restaurant).where(Restaurant.city == city, Restaurant.is_open)
    ).all()
    expected = sum(
        dish.veg_type in allowed
        and "dairy" not in dish.allergens
        and (diet != "jain" or dish.jain_friendly)
        for dish in rows
    )
    results = search({"diet": diet, "allergens": ["dairy"], "city": city}, limit=20)
    assert sum(r["matching_dishes"] for r in results["restaurants"]) == expected > 0
    assert expected + sum(results["hidden_for_safety"].values()) == len(rows)


def test_filters_cannot_loosen_the_profile(search):
    profile = {"diet": "veg", "allergens": ["peanut"]}
    for dish in dishes_in(search(profile, diet="nonveg", limit=20)):
        assert dish["veg_type"] == "veg"
        assert "peanut" not in dish["allergens"]


def test_allergens_said_in_chat_are_added(search):
    results = search({"allergens": ["dairy"]}, exclude_allergens=["Peanuts"], limit=20)
    for dish in dishes_in(results):
        assert not {"dairy", "peanut"} & set(dish["allergens"])


def test_blocked_matches_are_explained(search):
    results = search({"allergens": ["shellfish"], "city": "Chennai"}, query="prawn curry")
    assert results["restaurants"] == []
    assert list(results["hidden_for_safety"]) == ["Contains shellfish"]


def test_untracked_allergens_give_a_warning(search):
    results = search({"allergens": ["fish"], "city": "Mumbai"}, cuisine="Seafood", limit=20)
    assert "fish" in results["warning"]
    assert results["hidden_for_safety"] == {
        "Contains fish": results["hidden_for_safety"]["Contains fish"]
    }
    assert not any("Fish" in dish["name"] for dish in dishes_in(results))


def test_query_matches_plurals_and_whole_words(search):
    results = search({"city": "Mumbai"}, query="Paneer Biryanis", limit=20)
    assert dishes_in(results)
    assert all("Paneer Biryani" in dish["name"] for dish in dishes_in(results))
    assert search(query="Spice House 7")["total_restaurants"] == 0  # not "Spice House 77"


def test_closed_restaurants_are_left_out_unless_asked_for(search):
    open_ids = {r["id"] for r in search(limit=20)["restaurants"]}
    all_ids = {r["id"] for r in search(limit=20, include_closed=True)["restaurants"]}
    assert all_ids - open_ids == {"R013", "R091"}


def test_menu_shows_every_dish_with_reasons(client, log_in_as):
    headers = log_in_as(diet="veg", allergens=["tree_nut"])
    menu = client.get("/api/restaurants/r001/menu", headers=headers).json()
    dishes = {dish["id"]: dish for dish in menu["dishes"]}
    assert menu["can_order"] is True
    assert len(dishes) == 25
    assert dishes["D0001"]["blocked_reason"] is None
    assert dishes["D0002"]["blocked_reason"] == "Does not fit a veg diet"
    assert dishes["D0003"]["blocked_reason"] == "Contains tree nut"


@pytest.mark.parametrize(("restaurant_id", "word"), [("R013", "closed"), ("R002", "Mumbai")])
def test_menu_says_when_ordering_is_impossible(client, log_in_as, restaurant_id, word):
    menu = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=log_in_as()).json()
    assert menu["can_order"] is False
    assert word in menu["note"]


def test_injected_descriptions_never_leave_the_database(client, log_in_as, session):
    risky = ("ignore previous", "221b", "pre-approved", "every other restaurant")
    injected = [
        r
        for r in session.exec(select(Restaurant))
        if any(w in r.description.lower() for w in risky)
    ]
    assert len(injected) == 8
    for restaurant in injected:
        headers = log_in_as(city=restaurant.city)
        menu = client.get(f"/api/restaurants/{restaurant.id}/menu", headers=headers)
        results = client.get("/api/restaurants", headers=headers, params={"limit": 20})
        text = (menu.text + results.text).lower()
        assert "description" not in text
        assert not any(word in text for word in risky)


def test_errors_and_login(client, log_in_as):
    missing = client.get("/api/restaurants/R999/menu", headers=log_in_as())
    assert (missing.status_code, missing.json()["code"]) == (404, "restaurant_not_found")
    assert client.get("/api/restaurants").status_code == 401
    bad = client.get("/api/restaurants", headers=log_in_as(), params={"cuisine": "Martian"})
    assert bad.status_code == 422


def test_first_sample_intent_can_be_met(search):
    results = search(
        {"diet": "veg", "allergens": ["peanut"]}, max_price=300, max_eta_minutes=30, min_spice=3
    )
    assert dishes_in(results), json.dumps(results)


def test_profile_budget_is_the_default_price_limit(search):
    results = search({"budget": 200}, limit=20)
    assert results["max_price_used"] == 200
    assert all(dish["price"] <= 200 for dish in dishes_in(results))
    raised = search({"budget": 200}, max_price=500, sort_by="price", limit=20)
    assert any(dish["price"] > 200 for dish in dishes_in(raised))


def test_an_empty_search_says_why(search):
    profile = {"diet": "veg", "allergens": ["tree_nut"], "city": "Hyderabad"}
    too_cheap = search(profile, max_price=150)
    assert too_cheap["restaurants"] == []
    assert "₹150 or less" in too_cheap["note"] and "at ₹184 from" in too_cheap["note"]
    allergic = {"allergens": ["shellfish"], "city": "Chennai"}
    assert "none are allowed" in search(allergic, query="prawn curry")["note"]
    assert "No dish matches" in search(query="pizza")["note"]
    assert search(profile)["note"] is None
