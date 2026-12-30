"""
app/services/dietary_rules.py

Turns what an athlete typed about their diet, allergies and dislikes into the
foods they must not be offered. The three fields are free text, so an allergy
word nobody mapped is reported back instead of being silently ignored.
"""

import re
from dataclasses import dataclass, field
from typing import FrozenSet, Iterable, Optional, Set

MEAT = frozenset({"meat", "beef", "chicken"})
SEAFOOD = frozenset({"fish", "shellfish"})
NUTS = frozenset({"nut", "peanut"})

# An allergy covers everything made from the ingredient: milk also means whey.
_ALLERGY_WORDS = {
    **dict.fromkeys(
        ("milk", "dairy", "lactose", "casein", "whey", "yogurt", "yoghurt",
         "curd", "cheese", "butter", "kiri"),
        frozenset({"milk"}),
    ),
    **dict.fromkeys(("egg", "albumin", "biththara", "bittara"), frozenset({"egg"})),
    **dict.fromkeys(("fish", "tuna", "salmon", "malu"), frozenset({"fish"})),
    "seafood": SEAFOOD,
    **dict.fromkeys(
        ("shellfish", "prawn", "shrimp", "crab", "crustacean"),
        frozenset({"shellfish"}),
    ),
    **dict.fromkeys(("wheat", "flour"), frozenset({"wheat"})),
    **dict.fromkeys(("gluten", "celiac", "coeliac"), frozenset({"gluten", "wheat"})),
    # "Nuts" is used for both kinds, so it blocks both.
    "nut": NUTS,
    **dict.fromkeys(("peanut", "groundnut", "ratakaju"), frozenset({"peanut"})),
    **dict.fromkeys(("almond", "cashew", "walnut", "kaju"), frozenset({"nut"})),
    **dict.fromkeys(("soy", "soya", "soybean", "tofu"), frozenset({"soy"})),
    **dict.fromkeys(
        ("legume", "lentil", "dhal", "dal", "parippu", "chickpea", "kadala"),
        frozenset({"legume"}),
    ),
    "coconut": frozenset({"coconut"}),
    "meat": MEAT,
    "beef": frozenset({"beef"}),
    **dict.fromkeys(("chicken", "poultry"), frozenset({"chicken"})),
}

# A dislike is narrower: disliking yogurt says nothing about whey.
_DISLIKE_WORDS = {
    "dairy": frozenset({"milk"}),
    "meat": MEAT,
    "fish": frozenset({"fish"}),
    "seafood": SEAFOOD,
    "egg": frozenset({"egg"}),
    "nut": NUTS,
}

# Words that describe a food without naming one, or that only join words up.
_FILLER = frozenset(
    "a all allergic allergy also am an and any at avoid boiled brown but can cannot "
    "cant cooked diet do dont dry eat etc food for free fresh fried from green grilled "
    "have i im in intolerance intolerant is lean like medium mild my n na nil no none not "
    "nothing of or plain product red roasted sensitive serious severe steamed sweet "
    "the to very white whole with without".split()
)


def words(text: Optional[str]) -> Set[str]:
    return {_singular(w) for w in re.findall(r"[^\W\d_]+", (text or "").lower())}


def food_words(name: str) -> Set[str]:
    """The words of a food's name that say what it is, without "boiled" or "red"."""
    return words(name) - _FILLER


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("oes"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


@dataclass(frozen=True)
class DietaryRules:
    """What this athlete must not be offered."""

    ingredients: FrozenSet[str] = frozenset()
    names: FrozenSet[str] = frozenset()
    allergy_words: FrozenSet[str] = field(default=frozenset())

    @classmethod
    def of(
        cls,
        diet: Optional[str],
        allergies: Optional[str],
        dislikes: Optional[str],
    ) -> "DietaryRules":
        allergy = words(allergies) - _FILLER
        dislike = words(dislikes) - _FILLER
        ingredients: Set[str] = set(_diet_ingredients(diet))
        for word in allergy:
            ingredients |= _ALLERGY_WORDS.get(word, frozenset())
        for word in dislike:
            ingredients |= _DISLIKE_WORDS.get(word, frozenset())
        return cls(
            ingredients=frozenset(ingredients),
            names=frozenset(allergy | dislike),
            allergy_words=frozenset(allergy),
        )

    @property
    def restricted(self) -> bool:
        return bool(self.ingredients or self.names)

    def allows(self, name: str, contains: Iterable[str]) -> bool:
        return not (
            self.ingredients.intersection(contains)
            or self.names & food_words(name)
        )

    def unrecognised_allergies(self, known_names: Iterable[str]) -> Set[str]:
        """Allergy words that match neither an ingredient nor any food name, so
        nothing could be filtered for them."""
        named: Set[str] = set()
        for name in known_names:
            named |= words(name)
        return {
            w for w in self.allergy_words if w not in _ALLERGY_WORDS and w not in named
        }


def _diet_ingredients(diet: Optional[str]) -> Set[str]:
    text = (diet or "").lower()
    blocked: Set[str] = set()
    if "vegan" in text:
        blocked |= MEAT | SEAFOOD | {"egg", "milk"}
    elif re.search(r"(?<!non-)(?<!non )(?<!non)\bveg(etarian|gie)?\b", text):
        blocked |= MEAT | SEAFOOD
    elif "pescatarian" in text:
        blocked |= MEAT
    # "no beef", "without milk", "avoid eggs", "gluten free", "dairy-free"
    for match in re.finditer(
        r"\b(?:no|without|avoid)\s+([a-z]+)|\b([a-z]+)[\s-]free\b", text
    ):
        word = _singular(match[1] or match[2])
        blocked |= _ALLERGY_WORDS.get(word, frozenset())
    return blocked
