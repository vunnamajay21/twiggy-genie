"""Load the restaurants and dishes into the database.

Run with: uv run python -m app.seed
Safe to run again: existing rows are updated, not duplicated.
"""

import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, SQLModel

from app.db import create_tables, engine
from app.models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def upsert(session: Session, model: type[SQLModel], rows: list[dict]) -> int:
    """Insert rows; when an id already exists, update that row instead."""
    statement = insert(model)
    changes = {
        column.name: statement.excluded[column.name]
        for column in model.__table__.columns
        if not column.primary_key
    }
    session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=changes), rows)
    return len(rows)


def seed(session: Session) -> dict[str, int]:
    # Restaurants go first because every dish points at one.
    counts = {}
    for name, model in (("restaurants", Restaurant), ("dishes", Dish)):
        rows = json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))
        counts[name] = upsert(session, model, rows)
    session.commit()
    return counts


if __name__ == "__main__":
    create_tables()
    with Session(engine) as session:
        print("Seeded", seed(session))
