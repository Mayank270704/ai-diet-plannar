"""Structured food / nutrition data layer.

All macro values are stored **per 100 g (or 100 ml)** of the edible portion so
that portions can be scaled arithmetically by the planner.  Keeping a single
normalised unit is what makes this table swappable later: a real nutrition API
(USDA FDC, IFCT, Nutritionix...) only has to be adapted to `Food` and the rest
of the application keeps working unchanged.

Diet ladder
-----------
``vegan < vegetarian < eggitarian < nonveg``.  A food is allowed for a user when
``DIET_LEVEL[food.diet] <= DIET_LEVEL[user_diet]``.

Numbers are rounded reference values from common food composition tables. They
are good enough for meal planning, not for clinical work.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional

# --------------------------------------------------------------------------
# Vocabularies
# --------------------------------------------------------------------------

DIET_LEVEL = {"vegan": 0, "vegetarian": 1, "eggitarian": 2, "nonveg": 3}

GROCERY_GROUPS = [
    "Grains & Cereals",
    "Pulses & Legumes",
    "Vegetables",
    "Fruits",
    "Dairy",
    "Protein",
    "Nuts & Seeds",
    "Pantry & Condiments",
    "Other",
]

ALLERGENS = ["dairy", "gluten", "nuts", "peanut", "soy", "egg", "fish",
             "shellfish", "sesame"]

CUISINES = ["indian", "continental", "mediterranean", "asian"]

BUDGET_TIERS = {"low": 1, "medium": 2, "high": 3}


@dataclass(frozen=True)
class Food:
    id: str
    name: str
    group: str                 # grocery group
    role: str                  # grain | protein | veg | fruit | dairy | fat | condiment
    kcal: float                # per 100 g
    protein: float             # g per 100 g
    carbs: float               # g per 100 g
    fat: float                 # g per 100 g
    diet: str = "vegan"
    cuisines: tuple = ("indian", "continental", "mediterranean", "asian")
    allergens: tuple = ()
    budget: int = 2            # 1 cheap .. 3 premium
    unit: str = "g"            # g | ml
    piece_g: Optional[float] = None   # grams per countable piece
    piece_name: str = "piece"
    aliases: tuple = ()

    def macros_for(self, grams: float) -> Dict[str, float]:
        f = grams / 100.0
        return {
            "calories": self.kcal * f,
            "protein": self.protein * f,
            "carbs": self.carbs * f,
            "fat": self.fat * f,
        }


def _f(*args, **kwargs) -> Food:
    return Food(*args, **kwargs)


# --------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------

_FOODS: List[Food] = [
    # ---------------- Grains & cereals ----------------
    _f("rolled_oats", "Rolled oats", "Grains & Cereals", "grain", 379, 13.2, 67.7, 6.5,
       budget=2, aliases=("oats", "oatmeal")),
    _f("poha", "Poha (flattened rice)", "Grains & Cereals", "grain", 350, 6.6, 77.0, 1.2,
       cuisines=("indian",), budget=1),
    _f("rice_white", "Cooked white rice", "Grains & Cereals", "grain", 130, 2.7, 28.0, 0.3,
       cuisines=("indian", "asian", "continental"), budget=1, aliases=("rice", "chawal")),
    _f("rice_brown", "Cooked brown rice", "Grains & Cereals", "grain", 123, 2.7, 25.6, 1.0,
       cuisines=("indian", "asian", "continental"), budget=2),
    _f("roti", "Whole-wheat roti", "Grains & Cereals", "grain", 297, 9.5, 55.0, 4.5,
       cuisines=("indian",), allergens=("gluten",), budget=1,
       piece_g=40, piece_name="roti", aliases=("chapati", "phulka")),
    _f("bread_wholewheat", "Whole-wheat bread", "Grains & Cereals", "grain", 247, 13.0, 41.0, 3.4,
       cuisines=("continental", "mediterranean"), allergens=("gluten",), budget=2,
       piece_g=30, piece_name="slice"),
    _f("quinoa", "Cooked quinoa", "Grains & Cereals", "grain", 120, 4.4, 21.3, 1.9,
       cuisines=("continental", "mediterranean"), budget=3),
    _f("rava", "Rava / semolina", "Grains & Cereals", "grain", 360, 12.7, 72.8, 1.1,
       cuisines=("indian",), allergens=("gluten",), budget=1, aliases=("sooji", "semolina")),
    _f("dalia", "Dalia (broken wheat)", "Grains & Cereals", "grain", 342, 12.0, 69.0, 1.5,
       cuisines=("indian",), allergens=("gluten",), budget=1),
    _f("idli", "Idli", "Grains & Cereals", "grain", 130, 3.4, 26.0, 0.4,
       cuisines=("indian",), budget=1, piece_g=45, piece_name="idli"),
    _f("dosa", "Plain dosa", "Grains & Cereals", "grain", 170, 4.0, 30.0, 3.5,
       cuisines=("indian",), budget=1, piece_g=70, piece_name="dosa"),
    _f("pasta_ww", "Cooked whole-wheat pasta", "Grains & Cereals", "grain", 124, 5.3, 26.5, 0.5,
       cuisines=("continental", "mediterranean"), allergens=("gluten",), budget=2),
    _f("rice_noodles", "Cooked rice noodles", "Grains & Cereals", "grain", 109, 0.9, 25.0, 0.2,
       cuisines=("asian",), budget=2),
    _f("pita", "Wholemeal pita", "Grains & Cereals", "grain", 275, 9.0, 55.0, 1.2,
       cuisines=("mediterranean",), allergens=("gluten",), budget=2,
       piece_g=60, piece_name="pita"),
    _f("tortilla_ww", "Whole-wheat tortilla", "Grains & Cereals", "grain", 290, 8.0, 48.0, 7.0,
       cuisines=("continental", "mediterranean"), allergens=("gluten",), budget=2,
       piece_g=45, piece_name="tortilla"),
    _f("besan", "Besan (gram flour)", "Grains & Cereals", "grain", 387, 22.0, 58.0, 6.7,
       cuisines=("indian",), budget=1),
    _f("makhana", "Roasted makhana (fox nuts)", "Grains & Cereals", "grain", 347, 9.7, 77.0, 0.1,
       cuisines=("indian",), budget=2),
    _f("potato", "Boiled potato", "Vegetables", "grain", 87, 1.9, 20.1, 0.1,
       budget=1, aliases=("aloo",)),
    _f("sweet_potato", "Boiled sweet potato", "Vegetables", "grain", 90, 2.0, 20.7, 0.1,
       budget=2, aliases=("shakarkandi",)),

    # ---------------- Pulses & legumes ----------------
    _f("toor_dal", "Cooked toor dal", "Pulses & Legumes", "protein", 120, 7.0, 20.0, 0.6,
       cuisines=("indian",), budget=1, aliases=("dal", "arhar", "tur")),
    _f("moong_dal", "Cooked moong dal", "Pulses & Legumes", "protein", 105, 7.0, 18.0, 0.4,
       cuisines=("indian",), budget=1),
    _f("rajma", "Cooked rajma (kidney beans)", "Pulses & Legumes", "protein", 127, 8.7, 22.8, 0.5,
       cuisines=("indian", "mediterranean"), budget=1),
    _f("chickpeas", "Cooked chickpeas / chole", "Pulses & Legumes", "protein", 164, 8.9, 27.4, 2.6,
       cuisines=("indian", "mediterranean"), budget=1, aliases=("chana", "chole", "garbanzo")),
    _f("lentils_brown", "Cooked brown lentils", "Pulses & Legumes", "protein", 116, 9.0, 20.0, 0.4,
       cuisines=("mediterranean", "continental", "indian"), budget=1, aliases=("masoor",)),
    _f("roasted_chana", "Roasted black chana", "Pulses & Legumes", "protein", 364, 22.0, 58.0, 5.0,
       cuisines=("indian",), budget=1),
    _f("sprouts_moong", "Moong sprouts", "Pulses & Legumes", "protein", 30, 3.0, 6.0, 0.2,
       cuisines=("indian",), budget=1, aliases=("sprouts",)),
    _f("soya_chunks", "Cooked soya chunks", "Pulses & Legumes", "protein", 115, 17.0, 10.0, 0.5,
       cuisines=("indian", "asian"), allergens=("soy",), budget=1, aliases=("soy nuggets",)),
    _f("tofu", "Firm tofu", "Protein", "protein", 76, 8.0, 1.9, 4.8,
       cuisines=("asian", "continental"), allergens=("soy",), budget=2),
    _f("tempeh", "Tempeh", "Protein", "protein", 192, 19.0, 7.6, 11.0,
       cuisines=("asian", "continental"), allergens=("soy",), budget=3),
    _f("green_peas", "Green peas", "Vegetables", "protein", 81, 5.4, 14.0, 0.4,
       budget=1, aliases=("matar",)),

    # ---------------- Dairy ----------------
    _f("paneer", "Paneer", "Dairy", "protein", 265, 18.0, 3.6, 20.8,
       diet="vegetarian", cuisines=("indian",), allergens=("dairy",), budget=2,
       aliases=("cottage cheese",)),
    _f("greek_yogurt", "Greek yogurt (low fat)", "Dairy", "dairy", 59, 10.0, 3.6, 0.4,
       diet="vegetarian", cuisines=("continental", "mediterranean"), allergens=("dairy",), budget=3),
    _f("curd", "Curd / dahi", "Dairy", "dairy", 61, 3.5, 4.7, 3.3,
       diet="vegetarian", cuisines=("indian",), allergens=("dairy",), budget=1,
       aliases=("yogurt", "dahi")),
    _f("milk_toned", "Toned milk", "Dairy", "dairy", 58, 3.2, 4.8, 3.0,
       diet="vegetarian", allergens=("dairy",), budget=1, unit="ml", aliases=("milk", "doodh")),
    _f("buttermilk", "Buttermilk / chaas", "Dairy", "dairy", 40, 1.6, 4.8, 0.9,
       diet="vegetarian", cuisines=("indian",), allergens=("dairy",), budget=1, unit="ml"),
    _f("cheese", "Cheddar cheese", "Dairy", "fat", 402, 25.0, 1.3, 33.0,
       diet="vegetarian", cuisines=("continental", "mediterranean"), allergens=("dairy",), budget=3),
    _f("whey_protein", "Whey protein powder", "Protein", "protein", 380, 75.0, 10.0, 5.0,
       diet="vegetarian", allergens=("dairy",), budget=3),
    _f("soy_milk", "Unsweetened soy milk", "Dairy", "dairy", 54, 3.3, 6.0, 1.8,
       allergens=("soy",), budget=2, unit="ml"),
    _f("almond_milk", "Unsweetened almond milk", "Dairy", "dairy", 17, 0.6, 0.6, 1.2,
       allergens=("nuts",), budget=2, unit="ml"),

    # ---------------- Animal protein ----------------
    _f("egg", "Whole egg", "Protein", "protein", 155, 13.0, 1.1, 11.0,
       diet="eggitarian", allergens=("egg",), budget=1, piece_g=50, piece_name="egg"),
    _f("egg_white", "Egg white", "Protein", "protein", 52, 11.0, 0.7, 0.2,
       diet="eggitarian", allergens=("egg",), budget=1, piece_g=33, piece_name="egg white"),
    _f("chicken_breast", "Chicken breast", "Protein", "protein", 165, 31.0, 0.0, 3.6,
       diet="nonveg", budget=2, aliases=("chicken",)),
    _f("chicken_thigh", "Chicken thigh", "Protein", "protein", 209, 26.0, 0.0, 11.0,
       diet="nonveg", budget=2),
    _f("fish_rohu", "Rohu / local fish", "Protein", "protein", 97, 17.0, 0.0, 2.5,
       diet="nonveg", cuisines=("indian", "asian"), allergens=("fish",), budget=2,
       aliases=("fish",)),
    _f("salmon", "Salmon fillet", "Protein", "protein", 208, 20.0, 0.0, 13.0,
       diet="nonveg", cuisines=("continental", "mediterranean"), allergens=("fish",), budget=3),
    _f("tuna_canned", "Canned tuna in water", "Protein", "protein", 116, 26.0, 0.0, 1.0,
       diet="nonveg", cuisines=("continental", "mediterranean"), allergens=("fish",), budget=2),
    _f("prawns", "Prawns", "Protein", "protein", 99, 24.0, 0.2, 0.3,
       diet="nonveg", cuisines=("indian", "asian"), allergens=("shellfish",), budget=3),
    _f("mutton", "Mutton (lean)", "Protein", "protein", 258, 25.0, 0.0, 17.0,
       diet="nonveg", cuisines=("indian",), budget=3),

    # ---------------- Vegetables ----------------
    _f("spinach", "Spinach / palak", "Vegetables", "veg", 23, 2.9, 3.6, 0.4, budget=1),
    _f("mixed_veg", "Mixed vegetables", "Vegetables", "veg", 45, 2.5, 9.0, 0.3, budget=1),
    _f("cauliflower", "Cauliflower / gobi", "Vegetables", "veg", 25, 1.9, 5.0, 0.3, budget=1),
    _f("okra", "Okra / bhindi", "Vegetables", "veg", 33, 1.9, 7.0, 0.2,
       cuisines=("indian",), budget=1),
    _f("brinjal", "Brinjal / baingan", "Vegetables", "veg", 25, 1.0, 6.0, 0.2,
       cuisines=("indian", "mediterranean"), budget=1),
    _f("bottle_gourd", "Bottle gourd / lauki", "Vegetables", "veg", 14, 0.6, 3.4, 0.1,
       cuisines=("indian",), budget=1),
    _f("carrot", "Carrot", "Vegetables", "veg", 41, 0.9, 9.6, 0.2, budget=1),
    _f("tomato", "Tomato", "Vegetables", "veg", 18, 0.9, 3.9, 0.2, budget=1),
    _f("onion", "Onion", "Vegetables", "veg", 40, 1.1, 9.3, 0.1, budget=1),
    _f("cucumber", "Cucumber", "Vegetables", "veg", 15, 0.7, 3.6, 0.1, budget=1),
    _f("bell_pepper", "Bell pepper / capsicum", "Vegetables", "veg", 26, 1.0, 6.0, 0.3, budget=2),
    _f("broccoli", "Broccoli", "Vegetables", "veg", 34, 2.8, 7.0, 0.4,
       cuisines=("continental", "asian", "mediterranean"), budget=3),
    _f("cabbage", "Cabbage", "Vegetables", "veg", 25, 1.3, 5.8, 0.1, budget=1),
    _f("green_beans", "Green beans", "Vegetables", "veg", 31, 1.8, 7.0, 0.1, budget=1),
    _f("mushroom", "Mushrooms", "Vegetables", "veg", 22, 3.1, 3.3, 0.3,
       cuisines=("continental", "asian", "mediterranean"), budget=2),
    _f("lettuce", "Lettuce / salad greens", "Vegetables", "veg", 15, 1.4, 2.9, 0.2,
       cuisines=("continental", "mediterranean"), budget=2),
    _f("pumpkin", "Pumpkin / kaddu", "Vegetables", "veg", 26, 1.0, 6.5, 0.1, budget=1),
    _f("zucchini", "Zucchini", "Vegetables", "veg", 17, 1.2, 3.1, 0.3,
       cuisines=("continental", "mediterranean"), budget=3),

    # ---------------- Fruits ----------------
    _f("banana", "Banana", "Fruits", "fruit", 89, 1.1, 22.8, 0.3,
       budget=1, piece_g=118, piece_name="banana"),
    _f("apple", "Apple", "Fruits", "fruit", 52, 0.3, 13.8, 0.2,
       budget=2, piece_g=180, piece_name="apple"),
    _f("orange", "Orange", "Fruits", "fruit", 47, 0.9, 11.8, 0.1,
       budget=2, piece_g=150, piece_name="orange"),
    _f("papaya", "Papaya", "Fruits", "fruit", 43, 0.5, 10.8, 0.3, budget=1),
    _f("guava", "Guava", "Fruits", "fruit", 68, 2.6, 14.3, 1.0,
       cuisines=("indian",), budget=1),
    _f("mango", "Mango", "Fruits", "fruit", 60, 0.8, 15.0, 0.4,
       cuisines=("indian",), budget=2),
    _f("berries", "Mixed berries", "Fruits", "fruit", 50, 0.9, 12.0, 0.4,
       cuisines=("continental", "mediterranean"), budget=3),
    _f("pomegranate", "Pomegranate", "Fruits", "fruit", 83, 1.7, 18.7, 1.2, budget=3),
    _f("watermelon", "Watermelon", "Fruits", "fruit", 30, 0.6, 7.6, 0.2, budget=1),
    _f("dates", "Dates", "Fruits", "fruit", 282, 2.5, 75.0, 0.4,
       cuisines=("indian", "mediterranean"), budget=2, piece_g=8, piece_name="date"),

    # ---------------- Nuts, seeds & fats ----------------
    _f("almonds", "Almonds", "Nuts & Seeds", "fat", 579, 21.0, 21.6, 49.9,
       allergens=("nuts",), budget=3),
    _f("walnuts", "Walnuts", "Nuts & Seeds", "fat", 654, 15.0, 13.7, 65.0,
       allergens=("nuts",), budget=3),
    _f("cashews", "Cashews", "Nuts & Seeds", "fat", 553, 18.0, 30.0, 44.0,
       allergens=("nuts",), budget=3),
    _f("peanuts", "Peanuts", "Nuts & Seeds", "fat", 567, 26.0, 16.0, 49.0,
       allergens=("peanut",), budget=1),
    _f("peanut_butter", "Peanut butter", "Nuts & Seeds", "fat", 588, 25.0, 20.0, 50.0,
       allergens=("peanut",), budget=2),
    _f("chia_seeds", "Chia seeds", "Nuts & Seeds", "fat", 486, 17.0, 42.0, 31.0, budget=3),
    _f("flax_seeds", "Flax seeds", "Nuts & Seeds", "fat", 534, 18.0, 29.0, 42.0, budget=2),
    _f("pumpkin_seeds", "Pumpkin seeds", "Nuts & Seeds", "fat", 559, 30.0, 11.0, 49.0, budget=3),
    _f("sunflower_seeds", "Sunflower seeds", "Nuts & Seeds", "fat", 584, 21.0, 20.0, 51.0, budget=2),
    _f("coconut_grated", "Grated coconut", "Nuts & Seeds", "fat", 354, 3.3, 15.0, 33.0,
       cuisines=("indian", "asian"), budget=1),
    _f("ghee", "Ghee", "Pantry & Condiments", "fat", 900, 0.0, 0.0, 100.0,
       diet="vegetarian", cuisines=("indian",), allergens=("dairy",), budget=2),
    _f("butter", "Butter", "Pantry & Condiments", "fat", 717, 0.9, 0.1, 81.0,
       diet="vegetarian", allergens=("dairy",), budget=2),
    _f("olive_oil", "Olive oil", "Pantry & Condiments", "fat", 884, 0.0, 0.0, 100.0,
       cuisines=("continental", "mediterranean"), budget=3, unit="ml"),
    _f("mustard_oil", "Mustard / vegetable oil", "Pantry & Condiments", "fat", 884, 0.0, 0.0, 100.0,
       cuisines=("indian", "asian"), budget=1, unit="ml"),
    _f("tahini", "Tahini", "Pantry & Condiments", "fat", 595, 17.0, 21.0, 53.0,
       cuisines=("mediterranean",), allergens=("sesame",), budget=3),

    # ---------------- Pantry & condiments ----------------
    _f("hummus", "Hummus", "Pantry & Condiments", "condiment", 166, 7.9, 14.3, 9.6,
       cuisines=("mediterranean",), allergens=("sesame",), budget=3),
    _f("coconut_milk", "Coconut milk", "Pantry & Condiments", "condiment", 197, 2.0, 3.0, 21.0,
       cuisines=("indian", "asian"), budget=2, unit="ml"),
    _f("tomato_puree", "Tomato puree", "Pantry & Condiments", "condiment", 38, 1.6, 8.0, 0.2, budget=1),
    _f("soy_sauce", "Soy sauce", "Pantry & Condiments", "condiment", 53, 8.1, 4.9, 0.6,
       cuisines=("asian",), allergens=("soy", "gluten"), budget=1, unit="ml"),
    _f("honey", "Honey", "Pantry & Condiments", "condiment", 304, 0.3, 82.0, 0.0,
       diet="vegetarian", budget=2),
    _f("jaggery", "Jaggery", "Pantry & Condiments", "condiment", 383, 0.4, 98.0, 0.1,
       cuisines=("indian",), budget=1),
    _f("lemon", "Lemon", "Fruits", "condiment", 29, 1.1, 9.3, 0.3, budget=1),
    _f("ginger_garlic", "Ginger-garlic paste", "Pantry & Condiments", "condiment", 100, 4.0, 20.0, 0.7,
       budget=1),
    _f("fresh_herbs", "Coriander / fresh herbs", "Vegetables", "condiment", 23, 2.1, 3.7, 0.5, budget=1),
    _f("spices", "Everyday spice mix", "Pantry & Condiments", "condiment", 250, 10.0, 45.0, 8.0,
       budget=1),
    _f("sambar_powder", "Sambar powder", "Pantry & Condiments", "condiment", 300, 12.0, 45.0, 8.0,
       cuisines=("indian",), budget=1),
]

FOODS: Dict[str, Food] = {f.id: f for f in _FOODS}


# --------------------------------------------------------------------------
# Lookup helpers
# --------------------------------------------------------------------------

def get_food(food_id: str) -> Food:
    try:
        return FOODS[food_id]
    except KeyError as exc:  # pragma: no cover - guards template typos
        raise KeyError("Unknown food id: %r" % (food_id,)) from exc


def all_foods() -> List[Food]:
    return list(FOODS.values())


def diet_allows(food: Food, diet: str) -> bool:
    return DIET_LEVEL[food.diet] <= DIET_LEVEL.get(diet, 3)


def search_foods(text: str) -> List[Food]:
    """Fuzzy-ish lookup used by the assistant to resolve names users type."""
    needle = (text or "").strip().lower()
    if not needle:
        return []
    hits = []
    for food in _FOODS:
        haystack = [food.id.lower(), food.name.lower(), *[a.lower() for a in food.aliases]]
        if any(needle == h for h in haystack):
            hits.append((0, food))
        elif any(needle in h or h in needle for h in haystack):
            hits.append((1, food))
    hits.sort(key=lambda pair: pair[0])
    return [food for _, food in hits]
