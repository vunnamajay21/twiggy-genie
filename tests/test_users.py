from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from sqlmodel import select

from app.config import get_settings
from app.models import User
from app.normalise import normalise_allergens

PASSWORD = "correct-horse"


def new_user(**changes):
    return {
        "email": f"{uuid4().hex}@example.com",
        "password": PASSWORD,
        "name": "Asha",
        "city": "Pune",
        "address": "12 FC Road",
        "diet": "veg",
        "allergens": ["peanut"],
        "default_budget": 400,
    } | changes


def sign_up(client, **changes):
    body = new_user(**changes)
    response = client.post("/api/auth/signup", json=body)
    assert response.status_code == 201, response.text
    return body, {"Authorization": f"Bearer {response.json()['token']}"}


def signed(claims, secret=None):
    secret = secret or get_settings().jwt_secret.get_secret_value()
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


def test_sign_up_then_read_profile(client):
    body, headers = sign_up(client)
    profile = client.get("/api/me", headers=headers).json()
    assert profile["email"] == body["email"]
    assert profile["allergens"] == ["peanut"]
    assert "password" not in str(profile)


def test_password_is_stored_hashed(client, session):
    body, _ = sign_up(client)
    user = session.exec(select(User).where(User.email == body["email"])).one()
    assert user.password_hash.startswith("$argon2")


def test_log_in_ignores_email_case(client):
    body, _ = sign_up(client)
    login = {"email": body["email"].upper(), "password": PASSWORD}
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_failed_logins_look_the_same(client):
    body, _ = sign_up(client)
    wrong_password = client.post(
        "/api/auth/login", json={"email": body["email"], "password": "wrong-password"}
    )
    unknown_email = client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_email_can_only_register_once(client):
    body, _ = sign_up(client)
    again = client.post("/api/auth/signup", json=new_user(email=body["email"].upper()))
    assert again.status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        {"password": "short"},
        {"email": "not-an-email"},
        {"city": "Kolkata"},
        {"diet": "keto"},
        {"default_budget": 0},
        {"lat": 18.5},
    ],
)
def test_bad_sign_ups_are_rejected(client, change):
    assert client.post("/api/auth/signup", json=new_user(**change)).status_code == 422


def test_bad_tokens_are_rejected(client):
    _, headers = sign_up(client)
    user_id = client.get("/api/me", headers=headers).json()["id"]
    later = datetime.now(UTC) + timedelta(hours=1)
    earlier = datetime.now(UTC) - timedelta(hours=1)
    bad_headers = [
        {},
        {"Authorization": "Bearer nonsense"},
        signed({"sub": user_id, "exp": earlier}),
        signed({"sub": user_id}),
        signed({"sub": user_id, "exp": later}, secret="x" * 40),
        signed({"sub": str(uuid4()), "exp": later}),
        signed({"sub": "not-a-uuid", "exp": later}),
    ]
    for bad in bad_headers:
        assert client.get("/api/me", headers=bad).status_code == 401


def test_users_only_see_and_change_themselves(client):
    asha, asha_headers = sign_up(client)
    _, ravi_headers = sign_up(client, name="Ravi")
    client.patch("/api/me", headers=ravi_headers, json={"diet": "nonveg"})
    profile = client.get("/api/me", headers=asha_headers).json()
    assert (profile["email"], profile["name"], profile["diet"]) == (asha["email"], "Asha", "veg")


def test_update_changes_only_what_was_sent(client):
    _, headers = sign_up(client)
    profile = client.patch("/api/me", headers=headers, json={"allergens": ["Milk"]}).json()
    assert profile["allergens"] == ["dairy"]
    assert profile["default_budget"] == 400


def test_budget_can_be_cleared_but_diet_cannot(client):
    _, headers = sign_up(client)
    cleared = client.patch("/api/me", headers=headers, json={"default_budget": None})
    assert cleared.json()["default_budget"] is None
    assert client.patch("/api/me", headers=headers, json={"diet": None}).status_code == 422


def test_moving_city_needs_an_address_and_moves_the_location(client):
    _, headers = sign_up(client)
    assert client.patch("/api/me", headers=headers, json={"city": "Delhi"}).status_code == 422
    move = {"city": "Delhi", "address": "5 Janpath"}
    profile = client.patch("/api/me", headers=headers, json=move).json()
    assert (profile["city"], round(profile["lat"])) == ("Delhi", 29)


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_matches_the_contract(client, diet):
    body = {"diet": diet, "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 200
    assert list(response.json()) == ["token"]

    headers = {"Authorization": f"Bearer {response.json()['token']}"}
    profile = client.get("/api/me", headers=headers).json()
    assert profile["diet"] == diet
    assert profile["allergens"] == ["peanut"]
    assert profile["city"] == "Bengaluru"
    assert profile["default_budget"] == 500


def test_eval_token_creates_a_fresh_user_each_time(client):
    body = {"diet": "veg", "allergens": [], "city": "Pune"}  # some intents have no budget
    tokens = [client.post("/api/eval/token", json=body).json()["token"] for _ in range(2)]
    ids = {
        client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()["id"]
        for token in tokens
    }
    assert len(ids) == 2


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (["Peanuts"], ["peanut"]),
        (["tree nuts", "Tree-Nut"], ["tree_nut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["eggs", "milk", "prawns"], ["dairy", "egg", "shellfish"]),
        (["", "none"], []),
        (["mustard"], ["mustard"]),  # not tracked, but must not be forgotten
    ],
)
def test_allergen_words(words, expected):
    assert normalise_allergens(words) == expected
