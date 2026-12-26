"""Search and menus. The REST API and the MCP server both call these functions."""

from collections import Counter, defaultdict
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field
from sqlmodel import Session, select

from app.errors import TwiggyError
from app.models import Diet, Dish, Restaurant, User
from app.safety import allergen_warning, blocked_reason, words_in
from app.schemas import Allergens, DietChoice
from app.travel import travel_minutes

CUISINES = (
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
)


def normalise_cuisine(word: str) -> str:
    for cuisine in CUISINES:
        if words_in(cuisine) == words_in(word):
            return cuisine
    raise ValueError(f"Cuisine must be one of: {', '.join(CUISINES)}")


class SortBy(StrEnum):
    RATING = "rating"
    PRICE = "price"
    ETA = "eta"


# Shared by the REST API and the MCP tool, so both describe and check inputs the same way.
QueryText = Annotated[
    str, Field(max_length=100, description="Words in the dish or restaurant name, not adjectives")
]
Cuisine = Annotated[
    str, AfterValidator(normalise_cuisine), Field(description=f"One of: {', '.join(CUISINES)}")
]
ExtraDiet = Annotated[
    DietChoice, Field(description="Extra diet limit for this search, on top of the profile")
]
ExtraAllergens = Annotated[
    Allergens, Field(description="Allergens the user mentioned, on top of those in the profile")
]
MaxPrice = Annotated[
    int,
    Field(gt=0, description="Highest dish price in rupees. Left out, the profile's budget is used"),
]
MaxEta = Annotated[int, Field(gt=0, description="Longest delivery time in minutes")]
MinRating = Annotated[float, Field(ge=0, le=5, description="Lowest restaurant rating")]
MinSpice = Annotated[
    int, Field(ge=0, le=5, description="0 is not spicy, 5 is hottest. Use 3 for 'spicy'")
]
MaxSpice = Annotated[int, Field(ge=0, le=5, description="Use 2 for 'mild'")]
IncludeClosed = Annotated[bool, Field(description="Closed restaurants can't take orders")]
ResultLimit = Annotated[int, Field(ge=1, le=20, description="How many restaurants to return")]


class SearchFilters(BaseModel):
    """The user's own diet and allergens always apply; these filters can only narrow further."""

    query: QueryText | None = None
    cuisine: Cuisine | None = None
    diet: ExtraDiet | None = None
    exclude_allergens: ExtraAllergens = []
    max_price: MaxPrice | None = None
    max_eta_minutes: MaxEta | None = None
    min_rating: MinRating | None = None
    min_spice: MinSpice | None = None
    max_spice: MaxSpice | None = None
    include_closed: IncludeClosed = False
    sort_by: SortBy = SortBy.RATING
    limit: ResultLimit = 5


class DishView(BaseModel):
    id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_minutes: int | None = Field(description="Cooking plus travel; null if out of range")
    blocked_reason: str | None = Field(
        default=None, description="Why this user can't order it; null if they can"
    )


class RestaurantView(BaseModel):
    """Leaves out the description on purpose: some contain instructions aimed at AI assistants."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool


class RestaurantMatch(RestaurantView):
    matching_dishes: int
    dishes: list[DishView] = Field(description="The best few matches; get_menu shows everything")


class SearchResults(BaseModel):
    total_restaurants: int
    restaurants: list[RestaurantMatch]
    hidden_for_safety: dict[str, int] = Field(
        description="Dishes that matched but were left out for this user, counted by reason"
    )
    max_price_used: int | None = Field(description="The price limit that was applied, if any")
    note: str | None = Field(default=None, description="Why nothing was found")
    warning: str | None = None


class Menu(BaseModel):
    restaurant: RestaurantView
    can_order: bool
    note: str | None = None
    warning: str | None = None
    dishes: list[DishView]


DISHES_PER_RESTAURANT = 5
SORT_KEYS = {
    SortBy.RATING: lambda dish: (-dish.rating, dish.price, dish.id),
    SortBy.PRICE: lambda dish: (dish.price, -dish.rating, dish.id),
    SortBy.ETA: lambda dish: (dish.eta_minutes, -dish.rating, dish.id),
}


def travel_time(restaurant: Restaurant, user: User) -> int | None:
    """Minutes from the restaurant to the user, or None when it is in another city."""
    if restaurant.city != user.city:
        return None
    return travel_minutes(restaurant.lat, restaurant.lng, user.lat, user.lng)


def view_dish(dish: Dish, travel: int | None, reason: str | None = None) -> DishView:
    return DishView(
        **dish.model_dump(exclude={"restaurant_id"}, warnings=False),
        eta_minutes=None if travel is None else dish.prep_minutes + travel,
        blocked_reason=reason,
    )


def view_restaurant(restaurant: Restaurant) -> RestaurantView:
    return RestaurantView(**restaurant.model_dump(exclude={"description", "lat", "lng"}))


def matches(dish: DishView, filters: SearchFilters) -> bool:
    """Every filter on the dish itself except price, which search checks separately."""
    return (
        (filters.min_spice is None or dish.spice_level >= filters.min_spice)
        and (filters.max_spice is None or dish.spice_level <= filters.max_spice)
        and (filters.max_eta_minutes is None or dish.eta_minutes <= filters.max_eta_minutes)
    )


def why_nothing(
    cheapest: tuple[DishView, Restaurant] | None, hidden: Counter[str], max_price: int | None
) -> str:
    if cheapest:
        dish, restaurant = cheapest
        return (
            f"Nothing matches at ₹{max_price} or less. The cheapest match is {dish.name} at "
            f"₹{dish.price} from {restaurant.name}. "
            "Tell the user, and ask if they want to pay more."
        )
    if hidden:
        return "Dishes matched, but none are allowed for this user. See hidden_for_safety."
    return "No dish matches these filters. Other restaurants may be open: try fewer filters."


def search(session: Session, user: User, filters: SearchFilters) -> SearchResults:
    if filters.max_price is None and user.default_budget:
        filters = filters.model_copy(update={"max_price": user.default_budget})

    query = select(Dish, Restaurant).join(Restaurant).where(Restaurant.city == user.city)
    if not filters.include_closed:
        query = query.where(Restaurant.is_open)
    if filters.cuisine:
        query = query.where(Restaurant.cuisine == filters.cuisine)
    if filters.min_rating is not None:
        query = query.where(Restaurant.rating >= filters.min_rating)

    wanted_words = words_in(filters.query or "")
    allergens = sorted({*user.allergens, *filters.exclude_allergens})
    restaurants: dict[str, Restaurant] = {}
    travel: dict[str, int] = {}
    found: dict[str, list[DishView]] = defaultdict(list)
    hidden: Counter[str] = Counter()
    cheapest: tuple[DishView, Restaurant] | None = None  # allowed, but over the price limit

    for dish, restaurant in session.exec(query):
        if restaurant.id not in restaurants:
            restaurants[restaurant.id] = restaurant
            travel[restaurant.id] = travel_time(restaurant, user)
        if not wanted_words <= words_in(f"{dish.name} {restaurant.name} {restaurant.cuisine}"):
            continue
        view = view_dish(dish, travel[restaurant.id])
        if not matches(view, filters):
            continue
        reason = blocked_reason(dish, user.diet, allergens)
        if reason is None and filters.diet:
            reason = blocked_reason(dish, filters.diet, [])
        if filters.max_price is not None and view.price > filters.max_price:
            if reason is None and (cheapest is None or view.price < cheapest[0].price):
                cheapest = (view, restaurant)
        elif reason:
            hidden[reason] += 1
        else:
            found[restaurant.id].append(view)

    sort_key = SORT_KEYS[filters.sort_by]
    results = [
        RestaurantMatch(
            **view_restaurant(restaurants[restaurant_id]).model_dump(),
            matching_dishes=len(dishes),
            dishes=sorted(dishes, key=sort_key)[:DISHES_PER_RESTAURANT],
        )
        for restaurant_id, dishes in found.items()
    ]
    if filters.sort_by is SortBy.RATING:
        results.sort(key=lambda result: (-result.rating, result.id))
    else:
        results.sort(key=lambda result: sort_key(result.dishes[0]))
    return SearchResults(
        total_restaurants=len(results),
        restaurants=results[: filters.limit],
        hidden_for_safety=dict(hidden),
        max_price_used=filters.max_price,
        note=None if results else why_nothing(cheapest, hidden, filters.max_price),
        warning=allergen_warning(allergens),
    )


def find_restaurant(session: Session, restaurant_id: str) -> Restaurant:
    restaurant = session.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        raise TwiggyError("restaurant_not_found", f"No restaurant with id {restaurant_id}", 404)
    return restaurant


def order_problem(restaurant: Restaurant, user: User) -> TwiggyError | None:
    """Why this user can't order from this restaurant, or None if they can."""
    if not restaurant.is_open:
        return TwiggyError("restaurant_closed", f"{restaurant.name} is closed right now")
    if restaurant.city != user.city:
        message = f"{restaurant.name} is in {restaurant.city} and can't deliver to {user.city}"
        return TwiggyError("out_of_range", message)
    return None


def get_menu(session: Session, user: User, restaurant_id: str) -> Menu:
    """The whole menu. Dishes this user can't have are shown with the reason."""
    restaurant = find_restaurant(session, restaurant_id)
    travel = travel_time(restaurant, user)
    problem = order_problem(restaurant, user)
    dishes = session.exec(
        select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
    ).all()
    return Menu(
        restaurant=view_restaurant(restaurant),
        can_order=problem is None,
        note=problem.message if problem else None,
        warning=allergen_warning(user.allergens),
        dishes=[
            view_dish(dish, travel, blocked_reason(dish, Diet(user.diet), user.allergens))
            for dish in dishes
        ],
    )
