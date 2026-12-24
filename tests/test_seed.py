from sqlmodel import func, select

from app.models import Dish, Restaurant
from app.seed import seed


def count(session, model):
    return session.exec(select(func.count()).select_from(model)).one()


def test_loads_the_whole_dataset(session):
    assert count(session, Restaurant) == 120
    assert count(session, Dish) == 3000


def test_seeding_twice_does_not_duplicate(session):
    seed(session)
    assert count(session, Dish) == 3000


def test_dataset_ids_and_fields_are_kept(session):
    dish = session.get(Dish, "D0003")
    assert dish.name == "Rava Upma"
    assert dish.restaurant_id == "R001"
    assert dish.allergens == ["gluten", "tree_nut"]


def test_seeding_repairs_changed_rows(session):
    dish = session.get(Dish, "D0001")
    dish.price = 1
    session.add(dish)
    session.commit()

    seed(session)
    session.refresh(dish)
    assert dish.price == 343


def test_health_reports_row_counts(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "restaurants": 120, "dishes": 3000}
