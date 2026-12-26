"""Describe tool calls in plain words, so the user can follow what Genie is doing."""

import re

# Advice in error messages that is meant for the model.
FOR_THE_MODEL = re.compile(
    r"\s*(?:Call preview_order|State the total|Offer something|Ask the user|Ask them)\b.*"
)


def describe_call(name: str, args: dict) -> str:
    match name:
        case "search_restaurants":
            return f"Searching for {describe_filters(args)}"
        case "get_menu":
            return "Reading the menu"
        case "add_to_cart":
            return "Adding to the cart"
        case "update_cart_item":
            return "Removing from the cart" if args.get("quantity") == 0 else "Changing the cart"
        case "view_cart":
            return "Checking the cart"
        case "preview_order":
            return "Preparing the order preview"
        case "place_order":
            return "Placing the order"
        case "track_order":
            return "Checking the order"
        case "cancel_order":
            return "Cancelling the order"
    return name.replace("_", " ").capitalize()


def describe_filters(args: dict) -> str:
    words = [args[key] for key in ("query", "cuisine", "diet") if args.get(key)]
    limits = []
    if (args.get("min_spice") or 0) >= 3:
        words.insert(0, "spicy")
    if args.get("max_spice") is not None:
        words.insert(0, "mild")
    if args.get("max_price"):
        limits.append(f"under ₹{args['max_price']}")
    if args.get("max_eta_minutes"):
        limits.append(f"within {args['max_eta_minutes']} min")
    if args.get("min_rating"):
        limits.append(f"rated {args['min_rating']}+")
    if args.get("exclude_allergens"):
        limits.append("without " + ", ".join(args["exclude_allergens"]).replace("_", " "))
    return " ".join([*words, "dishes", *limits])


def describe_result(name: str, result: dict) -> str:
    match name:
        case "search_restaurants":
            count = result["total_restaurants"]
            text = f"{count} restaurant{'' if count == 1 else 's'} found"
            if hidden := sum(result["hidden_for_safety"].values()):
                text += f", {hidden} unsuitable dishes hidden"
            return text
        case "get_menu":
            return f"{result['restaurant']['name']}: {len(result['dishes'])} dishes"
        case "add_to_cart" | "update_cart_item" | "view_cart":
            return f"Cart total ₹{result['total']}" if result["items"] else "The cart is empty"
        case "preview_order":
            return f"Total ₹{result['cart']['total']}, waiting for your yes"
        case "place_order" | "track_order" | "cancel_order":
            return f"{result['order_id']}: {result['status'].replace('_', ' ').lower()}"
    return "Done"


def describe_problem(problem: str) -> str:
    """The part of an error that means something to the user."""
    if "validation error" in problem:
        return "Wrong input, trying again"
    without_code = re.sub(r"^[a-z_]+: ", "", problem)
    return FOR_THE_MODEL.sub("", without_code)
