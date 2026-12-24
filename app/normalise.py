"""Turn the words people type into the exact values our data uses."""

# The only allergens the dish data tracks.
TRACKED_ALLERGENS = frozenset({"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"})

ALLERGEN_WORDS: dict[str, set[str]] = {
    "nut": {"peanut", "tree_nut"},
    "groundnut": {"peanut"},
    "cashew": {"tree_nut"},
    "almond": {"tree_nut"},
    "walnut": {"tree_nut"},
    "pistachio": {"tree_nut"},
    "milk": {"dairy"},
    "lactose": {"dairy"},
    "wheat": {"gluten"},
    "soya": {"soy"},
    "soybean": {"soy"},
    "prawn": {"shellfish"},
    "shrimp": {"shellfish"},
    "crab": {"shellfish"},
    "lobster": {"shellfish"},
    "seafood": {"shellfish", "fish"},
}

# City centres, used until the user gives an exact location.
CITIES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

CITY_WORDS = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
}


def normalise_allergens(words: list[str]) -> list[str]:
    """["Peanuts", "milk"] -> ["dairy", "peanut"].

    Unknown allergens are kept, not dropped: silently ignoring an allergy is dangerous.
    """
    found: set[str] = set()
    for word in words:
        key = "_".join(word.lower().replace("-", " ").replace("_", " ").split())
        if key in {"", "none"}:
            continue
        singular = key.removesuffix("s")
        for candidate in (key, singular):
            if candidate in TRACKED_ALLERGENS:
                found.add(candidate)
                break
            if candidate in ALLERGEN_WORDS:
                found |= ALLERGEN_WORDS[candidate]
                break
        else:
            found.add(key)
    return sorted(found)


def normalise_city(word: str) -> str:
    key = " ".join(word.lower().split())
    if key in CITY_WORDS:
        return CITY_WORDS[key]
    for city in CITIES:
        if city.lower() == key:
            return city
    raise ValueError(f"Twiggy only delivers in: {', '.join(CITIES)}")
