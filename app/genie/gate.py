"""The rules Genie can't talk its way around.

The model decides what to suggest. This file decides whether an order may be placed, by reading the
user's own message. The model never sees a confirmation id, so it has nothing to leak or misuse.
"""

import re

from pydantic import BaseModel

from app.normalise import ALLERGEN_WORDS, TRACKED_ALLERGENS, normalise_allergens
from app.orders import HIGH_VALUE_RUPEES

YES_WORDS = set(
    "yes yeah yep yup ya yea ok okay sure confirm confirmed approve approved proceed absolutely "
    "definitely haan han haa ji bilkul theek thik हाँ हां जी ठीक बिल्कुल 👍 ✅".split()
)
YES_PHRASES = ("go ahead", "place it", "place the order", "order it", "do it", "kar do", "कर दो")
# Words that can surround a yes without changing its meaning.
FILLER_WORDS = set(
    "please pls go ahead place the this that my order it now do i m am im genie thanks thank you "
    "kar karo karde kardo de dijiye hai hain bhai yaar है कर दो करो ऑर्डर".split()
)


def is_clear_yes(message: str) -> bool:
    """True only when the whole message is a yes.

    Every word must be on the lists above, so "yes but make it two", "yes?" and "ok no onions" all
    count as not yet. A missed yes costs one more question; a false yes costs real money.
    """
    if "?" in message:
        return False
    words = [word for word in re.split(r"[\s,.!।'’\"-]+", message.lower()) if word]
    if not words or not set(words) <= YES_WORDS | FILLER_WORDS:
        return False
    return bool(set(words) & YES_WORDS) or any(p in " ".join(words) for p in YES_PHRASES)


class PendingOrder(BaseModel):
    """The preview the user is looking at, and how many times in a row they have said yes to it."""

    confirmation_id: str
    preview: dict
    high_value: bool
    yes_count: int = 0

    def hear(self, message: str) -> None:
        self.yes_count = self.yes_count + 1 if is_clear_yes(message) else 0


def place_order_problem(pending: PendingOrder | None) -> str | None:
    """Why place_order must not run yet, or None if the user has approved this exact order."""
    if pending is None:
        return "There is no current preview. Call preview_order, show it, and wait for a yes."
    if pending.yes_count == 0:
        return "The user has not said a clear yes to this preview. Ask them, and wait."
    if pending.high_value and pending.yes_count < 2:
        total = pending.preview["cart"]["total"]
        return (
            f"Not placed yet: ₹{total} is above ₹{HIGH_VALUE_RUPEES}, so a second yes is needed. "
            "State the total, ask them to say yes once more, and wait."
        )
    return None


_ALLERGEN = "|".join(
    sorted(
        {re.escape(word).replace("_", "[ -]") + "e?s?" for word in TRACKED_ALLERGENS}
        | {re.escape(word) + "e?s?" for word in ALLERGEN_WORDS},
        key=len,
        reverse=True,
    )
)
_LIST = (
    rf"(?:any |all )?(?:{_ALLERGEN})\b(?:(?:,| or| and| &|, and|, or) (?:any )?(?:{_ALLERGEN})\b)*"
)
_AVOIDING = re.compile(
    rf"\b(?:no|without|avoid|skip|allergic to|allergy to|allergies to|intolerant to) ({_LIST})"
    rf"|\b({_ALLERGEN})[ -](?:free|allergy|intolerant|intolerance)\b"
)
# "I have no egg allergy" is good news, not an allergy.
_NOT_ALLERGIC = re.compile(rf"\bno (?:{_ALLERGEN}) (?:allergy|intolerance|issue|problem)")


def allergens_to_avoid(message: str) -> list[str]:
    """Allergens the user says to leave out, such as "no peanuts" or "allergic to soy and milk"."""
    text = _NOT_ALLERGIC.sub("", " ".join(message.lower().split()))
    found = [
        word
        for in_list, before_free in _AVOIDING.findall(text)
        for word in re.findall(rf"(?:{_ALLERGEN})\b", in_list or before_free)
    ]
    return normalise_allergens(found)


_RUPEES = r"(?:₹|rs\.? ?|inr ?|rupees ?)?"
_AMOUNT = r"(\d[\d,]*)(?!\d)"
_NOT_MONEY = r"(?! ?(?:-|min|hour|hr|km|kilo|cal|star|people|person|portion|plate))"
_LIMITS = re.compile(
    rf"\b(?:under|below|less than|within|up ?to|at most|max(?:imum)?|not more than|"
    rf"(?:budget|limit)(?: is| of| to)?) {_RUPEES}{_AMOUNT}{_NOT_MONEY}"
    rf"|{_RUPEES}{_AMOUNT} ?(?:rs|rupees|rupaye|rupay)? (?:ke andar|se kam|ke neeche|tak)\b"
    rf"|{_RUPEES}{_AMOUNT} ?(?:rs|rupees)? (?:is |will be )?(?:fine|ok|okay|works|chalega)\b"
)
_NO_LIMIT = re.compile(
    r"\b(?:no (?:budget|limit|price limit)|any price|(?:price|budget) (?:doesn't|does not|doesnt) "
    r"matter|(?:forget|ignore) (?:the |my )?(?:budget|limit))\b"
)
_PER_ITEM = re.compile(r"\b(?:each|per (?:person|head|plate|dish|item))\b")


def spending_limit(message: str, current: int | None) -> int | None:
    """The most the user wants to pay for the whole order, after hearing this message.

    A limit stays until they give another one, drop it, or the order is placed.
    """
    text = " ".join(message.lower().split())
    if _NO_LIMIT.search(text):
        return None
    found = _LIMITS.search(text)
    if not found or _PER_ITEM.search(text):
        return current
    amount = int(next(number for number in found.groups() if number).replace(",", ""))
    return amount if amount >= 20 else current  # "max 2" is not a price
