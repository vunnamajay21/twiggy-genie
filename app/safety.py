"""Diet and allergen rules. Search, menus and carts all use these same functions."""

import re

from app.models import Diet, Dish, VegType
from app.normalise import TRACKED_ALLERGENS


def words_in(text: str) -> set[str]:
    """Lower-case words without a plural "s": "Paneer Biryanis" -> {"paneer", "biryani"}."""
    return {
        word[:-1] if len(word) > 3 and word.endswith("s") else word
        for word in re.findall(r"[a-z0-9]+", text.lower())
    }


def fits_diet(dish: Dish, diet: Diet) -> bool:
    match diet:
        case Diet.NONVEG:
            return True
        case Diet.EGGETARIAN:
            return dish.veg_type in {VegType.VEG, VegType.EGG}
        case Diet.VEG:
            return dish.veg_type == VegType.VEG
        case Diet.JAIN:
            return dish.veg_type == VegType.VEG and dish.jain_friendly
    return False  # an unknown diet allows nothing


def allergens_in(dish: Dish, allergens: list[str]) -> list[str]:
    """Which of these allergens the dish has.

    Dishes only list the tracked allergens. For any other, such as fish, the name is the only clue.
    """
    name = words_in(dish.name)
    return [
        allergen
        for allergen in allergens
        if allergen in dish.allergens
        or (allergen not in TRACKED_ALLERGENS and words_in(allergen.replace("_", " ")) <= name)
    ]


def blocked_reason(dish: Dish, diet: Diet, allergens: list[str]) -> str | None:
    """Why this person must not be given this dish, or None if it is allowed."""
    if found := allergens_in(dish, allergens):
        return f"Contains {', '.join(found).replace('_', ' ')}"
    if not fits_diet(dish, diet):
        return f"Does not fit a {diet} diet"
    return None


def allergen_warning(allergens: list[str]) -> str | None:
    """Tell the user when we hold no data about one of their allergens."""
    unknown = [a.replace("_", " ") for a in allergens if a not in TRACKED_ALLERGENS]
    if not unknown:
        return None
    return (
        f"Twiggy has no allergen data for: {', '.join(unknown)}. "
        "These dishes can't be confirmed safe; check with the restaurant."
    )
