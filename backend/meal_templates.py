"""Meal templates: composable recipes built from `food_data` entries.

A template is a *shape* of a meal, not a fixed portion.  Each component declares
a base portion plus a min/max window, and the planner scales the components to
land on the calorie/protein target computed for that meal slot.  The template's
diet level, allergens, cuisines and budget tier are all **derived** from its
components so a template can never drift out of sync with the food table.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .food_data import DIET_LEVEL, Food, get_food

SLOTS = ["breakfast", "lunch", "dinner", "snack"]


@dataclass(frozen=True)
class Component:
    food_id: str
    base_g: float
    min_g: float
    max_g: float
    scalable: bool = True   # condiments/oils stay near their base portion


@dataclass
class MealTemplate:
    id: str
    name: str
    slots: Tuple[str, ...]
    components: Tuple[Component, ...]
    prep: str
    cuisines: Tuple[str, ...] = ("indian",)
    tags: Tuple[str, ...] = ()

    # derived
    diet: str = field(init=False, default="vegan")
    allergens: frozenset = field(init=False, default=frozenset())
    budget: int = field(init=False, default=1)
    food_ids: frozenset = field(init=False, default=frozenset())

    def __post_init__(self) -> None:
        foods = [get_food(c.food_id) for c in self.components]
        level = max(DIET_LEVEL[f.diet] for f in foods)
        self.diet = next(k for k, v in DIET_LEVEL.items() if v == level)
        self.allergens = frozenset(a for f in foods for a in f.allergens)
        self.budget = max(f.budget for f in foods)
        self.food_ids = frozenset(f.id for f in foods)

    def foods(self) -> List[Food]:
        return [get_food(c.food_id) for c in self.components]

    def protein_component(self) -> Optional[Component]:
        """The component the planner nudges when protein falls short."""
        best, best_p = None, 0.0
        for c in self.components:
            if not c.scalable:
                continue
            f = get_food(c.food_id)
            if f.role in ("protein", "dairy") and f.protein > best_p:
                best, best_p = c, f.protein
        return best


def C(food_id: str, base: float, lo: float, hi: float, scalable: bool = True) -> Component:
    return Component(food_id, base, lo, hi, scalable)


_T = []


def _t(*args, **kwargs) -> None:
    _T.append(MealTemplate(*args, **kwargs))


# ==========================================================================
# BREAKFAST
# ==========================================================================

_t("poha_plate", "Vegetable Poha with Peanuts", ("breakfast",), (
    C("poha", 60, 40, 100),
    C("onion", 30, 20, 50),
    C("green_peas", 30, 20, 60),
    C("peanuts", 12, 8, 25),
    C("mustard_oil", 5, 4, 9, scalable=False),
    C("lemon", 8, 5, 12, scalable=False),
    C("spices", 3, 2, 5, scalable=False),
), "Soak poha 2 min and drain. Temper mustard seeds and curry leaves in oil, "
   "saute onion and peas, fold in poha, finish with peanuts and lemon.",
   cuisines=("indian",), tags=("quick", "light"))

_t("upma_bowl", "Rava Upma with Vegetables", ("breakfast",), (
    C("rava", 55, 40, 90),
    C("mixed_veg", 70, 50, 120),
    C("peanuts", 10, 6, 20),
    C("mustard_oil", 6, 4, 10, scalable=False),
    C("spices", 3, 2, 5, scalable=False),
), "Dry-roast rava until fragrant. Temper spices, add vegetables and hot water "
   "(1:2.5), stir in rava slowly and cook covered 4-5 minutes.",
   cuisines=("indian",))

_t("idli_sambar", "Idli with Sambar", ("breakfast", "dinner"), (
    C("idli", 135, 90, 225),
    C("toor_dal", 120, 80, 200),
    C("mixed_veg", 60, 40, 100),
    C("sambar_powder", 6, 4, 10, scalable=False),
    C("coconut_grated", 10, 6, 18),
), "Steam idlis 10-12 minutes. Simmer toor dal with vegetables, tamarind and "
   "sambar powder; temper and serve hot with coconut chutney.",
   cuisines=("indian",), tags=("south-indian", "fermented"))

_t("masala_oats", "Masala Oats with Sprouts", ("breakfast",), (
    C("rolled_oats", 50, 35, 80),
    C("sprouts_moong", 60, 40, 100),
    C("mixed_veg", 60, 40, 110),
    C("mustard_oil", 5, 4, 8, scalable=False),
    C("spices", 3, 2, 5, scalable=False),
), "Saute vegetables and sprouts with spices, add oats and 250 ml water, "
   "simmer 4 minutes until creamy.",
   cuisines=("indian",), tags=("high-fibre",))

_t("besan_chilla", "Besan Chilla with Mint Chutney", ("breakfast", "snack"), (
    C("besan", 55, 40, 85),
    C("onion", 35, 20, 60),
    C("tomato", 35, 20, 60),
    C("fresh_herbs", 10, 5, 15, scalable=False),
    C("mustard_oil", 6, 4, 10, scalable=False),
), "Whisk besan with water to a pouring batter, fold in chopped vegetables, "
   "cook on a non-stick pan 2 minutes per side.",
   cuisines=("indian",), tags=("high-protein", "gluten-free"))

_t("moong_chilla_curd", "Moong Dal Chilla with Curd", ("breakfast",), (
    C("moong_dal", 150, 110, 240),
    C("onion", 30, 20, 50),
    C("curd", 100, 70, 160),
    C("mustard_oil", 6, 4, 10, scalable=False),
), "Grind soaked moong dal to a batter with ginger and green chilli, cook thin "
   "pancakes and serve with chilled curd.",
   cuisines=("indian",), tags=("high-protein",))

_t("paratha_curd", "Stuffed Aloo Paratha with Curd", ("breakfast",), (
    C("roti", 80, 40, 120),
    C("potato", 90, 60, 150),
    C("curd", 120, 80, 200),
    C("ghee", 6, 4, 10, scalable=False),
    C("spices", 3, 2, 5, scalable=False),
), "Stuff seasoned mashed potato into wheat dough, roll and cook on a tawa with "
   "a little ghee. Serve with curd.",
   cuisines=("indian",), tags=("comfort",))

_t("dosa_chutney", "Dosa with Coconut Chutney", ("breakfast", "dinner"), (
    C("dosa", 140, 70, 210),
    C("toor_dal", 100, 70, 170),
    C("coconut_grated", 20, 12, 30),
    C("mustard_oil", 5, 4, 8, scalable=False),
), "Spread batter thin on a hot tawa, drizzle oil and crisp it. Blend coconut "
   "with roasted gram and green chilli for the chutney.",
   cuisines=("indian",))

_t("dalia_porridge", "Savoury Dalia Porridge", ("breakfast",), (
    C("dalia", 55, 40, 85),
    C("mixed_veg", 80, 50, 130),
    C("curd", 80, 50, 130),
    C("ghee", 5, 4, 8, scalable=False),
), "Roast dalia, pressure-cook with vegetables and 3 parts water for 2 whistles, "
   "finish with ghee and serve with curd.",
   cuisines=("indian",), tags=("high-fibre",))

_t("egg_bhurji_toast", "Egg Bhurji with Toast", ("breakfast",), (
    C("egg", 100, 50, 200),
    C("bread_wholewheat", 60, 30, 90),
    C("onion", 35, 20, 55),
    C("tomato", 35, 20, 55),
    C("mustard_oil", 5, 4, 9, scalable=False),
), "Scramble eggs into sauteed onion and tomato with turmeric and chilli; serve "
   "on toasted whole-wheat bread.",
   cuisines=("indian", "continental"), tags=("high-protein",))

_t("paneer_bhurji_roti", "Paneer Bhurji with Roti", ("breakfast", "dinner"), (
    C("paneer", 90, 60, 150),
    C("roti", 80, 40, 120),
    C("onion", 40, 25, 60),
    C("tomato", 40, 25, 60),
    C("mustard_oil", 6, 4, 10, scalable=False),
), "Crumble paneer into a masala of onion, tomato and capsicum; cook 3 minutes "
   "and serve with hot rotis.",
   cuisines=("indian",), tags=("high-protein",))

_t("sprouts_chaat", "Sprouts Chaat Bowl", ("breakfast", "snack"), (
    C("sprouts_moong", 150, 100, 250),
    C("onion", 30, 20, 50),
    C("tomato", 40, 25, 60),
    C("cucumber", 50, 30, 80),
    C("lemon", 10, 6, 14, scalable=False),
    C("peanuts", 12, 8, 22),
), "Steam sprouts 3 minutes, toss with chopped vegetables, roasted peanuts, "
   "lemon, chaat masala and coriander.",
   cuisines=("indian",), tags=("no-cook", "high-fibre"))

_t("oats_porridge", "Oats Porridge with Banana & Almonds", ("breakfast",), (
    C("rolled_oats", 50, 35, 85),
    C("milk_toned", 200, 150, 300),
    C("banana", 90, 60, 140),
    C("almonds", 12, 8, 25),
    C("chia_seeds", 8, 5, 15),
), "Simmer oats in milk 5 minutes, top with sliced banana, chopped almonds and "
   "chia seeds.",
   cuisines=("continental",))

_t("yogurt_parfait", "Greek Yogurt Parfait", ("breakfast", "snack"), (
    C("greek_yogurt", 180, 120, 280),
    C("berries", 80, 50, 130),
    C("rolled_oats", 25, 15, 45),
    C("walnuts", 12, 8, 22),
    C("honey", 8, 5, 14, scalable=False),
), "Layer Greek yogurt with berries, toasted oats and walnuts; drizzle honey.",
   cuisines=("continental",), tags=("no-cook", "high-protein"))

_t("scrambled_eggs_toast", "Scrambled Eggs on Toast with Avocado Salad",
   ("breakfast",), (
    C("egg", 100, 50, 200),
    C("bread_wholewheat", 60, 30, 90),
    C("lettuce", 50, 30, 80),
    C("tomato", 50, 30, 80),
    C("olive_oil", 6, 4, 10, scalable=False),
), "Soft-scramble eggs over low heat, serve on toast with a lightly dressed "
   "salad.",
   cuisines=("continental",), tags=("high-protein",))

_t("tofu_scramble", "Turmeric Tofu Scramble", ("breakfast",), (
    C("tofu", 160, 110, 260),
    C("bell_pepper", 60, 40, 90),
    C("spinach", 60, 40, 90),
    C("bread_wholewheat", 60, 30, 90),
    C("olive_oil", 6, 4, 10, scalable=False),
), "Crumble tofu into hot oil with turmeric and black salt, add peppers and "
   "spinach, cook 4 minutes; serve with toast.",
   cuisines=("continental",), tags=("vegan", "high-protein"))

_t("pb_toast_fruit", "Peanut Butter Toast with Fruit", ("breakfast", "snack"), (
    C("bread_wholewheat", 60, 30, 90),
    C("peanut_butter", 25, 15, 40),
    C("apple", 130, 90, 200),
    C("milk_toned", 180, 120, 280),
), "Toast the bread, spread peanut butter, serve with sliced apple and a glass "
   "of milk.",
   cuisines=("continental",), tags=("no-cook",))

_t("smoothie_bowl", "Protein Smoothie Bowl", ("breakfast", "snack"), (
    C("greek_yogurt", 150, 100, 240),
    C("banana", 100, 70, 150),
    C("berries", 70, 40, 110),
    C("rolled_oats", 25, 15, 40),
    C("flax_seeds", 10, 6, 18),
), "Blend yogurt, banana and berries; pour into a bowl and top with oats and "
   "ground flax seed.",
   cuisines=("continental",), tags=("no-cook",))

# ==========================================================================
# LUNCH / DINNER - Indian
# ==========================================================================

_t("dal_rice_sabzi", "Dal, Rice and Seasonal Sabzi", ("lunch", "dinner"), (
    C("toor_dal", 200, 140, 320),
    C("rice_white", 150, 90, 260),
    C("mixed_veg", 120, 80, 180),
    C("ghee", 6, 4, 10, scalable=False),
    C("spices", 4, 3, 6, scalable=False),
), "Pressure-cook dal with turmeric, temper with cumin and garlic. Stir-fry the "
   "sabzi with minimal oil and serve with steamed rice.",
   cuisines=("indian",), tags=("everyday",))

_t("rajma_chawal", "Rajma Chawal with Salad", ("lunch", "dinner"), (
    C("rajma", 200, 140, 320),
    C("rice_brown", 150, 90, 250),
    C("onion", 40, 25, 60),
    C("tomato_puree", 60, 40, 90),
    C("cucumber", 70, 50, 110),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Cook soaked rajma until soft, simmer in an onion-tomato masala 15 minutes, "
   "serve over brown rice with kachumber salad.",
   cuisines=("indian",), tags=("comfort", "high-fibre"))

_t("chole_roti", "Chole with Roti", ("lunch", "dinner"), (
    C("chickpeas", 180, 130, 290),
    C("roti", 80, 40, 160),
    C("onion", 40, 25, 60),
    C("tomato_puree", 60, 40, 90),
    C("mustard_oil", 7, 5, 11, scalable=False),
    C("spices", 4, 3, 6, scalable=False),
), "Simmer boiled chickpeas in a spiced onion-tomato base for 12 minutes; serve "
   "with fresh rotis and onion rings.",
   cuisines=("indian",), tags=("high-fibre",))

_t("paneer_curry_roti", "Paneer Butter-Free Curry with Roti", ("lunch", "dinner"), (
    C("paneer", 110, 70, 170),
    C("roti", 80, 40, 160),
    C("tomato_puree", 70, 50, 100),
    C("onion", 40, 25, 60),
    C("mixed_veg", 80, 50, 120),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Blend a tomato-onion-cashew base, simmer, add pan-seared paneer cubes and "
   "kasuri methi. Serve with roti.",
   cuisines=("indian",), tags=("high-protein",))

_t("palak_paneer_roti", "Palak Paneer with Roti", ("lunch", "dinner"), (
    C("paneer", 100, 70, 160),
    C("spinach", 180, 130, 260),
    C("roti", 80, 40, 150),
    C("onion", 35, 20, 55),
    C("ghee", 7, 5, 11, scalable=False),
), "Blanch and puree spinach, cook with ginger-garlic and a little cream-free "
   "masala, fold in paneer cubes.",
   cuisines=("indian",), tags=("iron-rich",))

_t("soya_curry_roti", "Soya Chunk Curry with Roti", ("lunch", "dinner"), (
    C("soya_chunks", 170, 120, 270),
    C("roti", 80, 40, 150),
    C("onion", 40, 25, 60),
    C("tomato_puree", 60, 40, 90),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Boil and squeeze soya chunks, simmer in onion-tomato masala 10 minutes; "
   "serve with roti.",
   cuisines=("indian",), tags=("high-protein", "budget"))

_t("khichdi_curd", "Moong Dal Khichdi with Curd", ("lunch", "dinner"), (
    C("moong_dal", 180, 130, 280),
    C("rice_white", 130, 80, 220),
    C("mixed_veg", 100, 60, 160),
    C("curd", 120, 80, 180),
    C("ghee", 7, 5, 11, scalable=False),
), "Pressure-cook rice, dal and vegetables with turmeric for 3 whistles; temper "
   "with cumin ghee and serve with curd.",
   cuisines=("indian",), tags=("light", "gut-friendly"))

_t("veg_pulao_raita", "Vegetable Pulao with Raita", ("lunch", "dinner"), (
    C("rice_brown", 160, 100, 260),
    C("mixed_veg", 130, 90, 190),
    C("green_peas", 50, 30, 80),
    C("curd", 120, 80, 180),
    C("ghee", 7, 5, 11, scalable=False),
    C("cashews", 12, 8, 20),
), "Saute whole spices and vegetables, add soaked rice and 1.5x water, cook "
   "covered. Serve with cucumber raita.",
   cuisines=("indian",))

_t("sambar_rice", "Sambar Rice with Poriyal", ("lunch", "dinner"), (
    C("toor_dal", 190, 140, 300),
    C("rice_white", 150, 90, 250),
    C("cabbage", 100, 70, 150),
    C("coconut_grated", 15, 10, 25),
    C("sambar_powder", 7, 5, 10, scalable=False),
    C("mustard_oil", 6, 4, 10, scalable=False),
), "Cook dal with vegetables, tamarind and sambar powder; mix with hot rice. "
   "Stir-fry cabbage with mustard seeds and coconut.",
   cuisines=("indian",), tags=("south-indian",))

_t("chicken_curry_rice", "Home-Style Chicken Curry with Rice", ("lunch", "dinner"), (
    C("chicken_breast", 140, 100, 220),
    C("rice_white", 150, 90, 250),
    C("onion", 50, 30, 70),
    C("tomato_puree", 60, 40, 90),
    C("mustard_oil", 8, 5, 12, scalable=False),
    C("spices", 4, 3, 6, scalable=False),
), "Brown onions, add ginger-garlic and spices, then chicken; cook covered 18 "
   "minutes until tender. Serve with steamed rice.",
   cuisines=("indian",), tags=("high-protein",))

_t("fish_curry_rice", "Coastal Fish Curry with Rice", ("lunch", "dinner"), (
    C("fish_rohu", 160, 110, 240),
    C("rice_white", 150, 90, 250),
    C("coconut_milk", 60, 40, 90),
    C("tomato", 50, 30, 70),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Simmer fish gently in a coconut-tamarind gravy for 8 minutes; do not stir "
   "hard. Serve with rice.",
   cuisines=("indian",), tags=("omega-3",))

_t("egg_curry_roti", "Egg Curry with Roti", ("lunch", "dinner"), (
    C("egg", 100, 50, 150),
    C("roti", 80, 40, 150),
    C("onion", 45, 30, 65),
    C("tomato_puree", 60, 40, 90),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Halve boiled eggs and simmer 5 minutes in a spiced onion-tomato gravy; "
   "serve with roti.",
   cuisines=("indian",), tags=("budget", "high-protein"))

_t("mutton_curry_rice", "Slow-Cooked Mutton Curry with Rice", ("lunch", "dinner"), (
    C("mutton", 130, 90, 190),
    C("rice_white", 150, 90, 240),
    C("onion", 50, 30, 70),
    C("curd", 60, 40, 90),
    C("mustard_oil", 8, 5, 12, scalable=False),
), "Marinate mutton in curd and spices, pressure-cook with browned onions for "
   "6-7 whistles. Rest before serving.",
   cuisines=("indian",), tags=("weekend",))

_t("prawn_masala_rice", "Prawn Masala with Rice", ("lunch", "dinner"), (
    C("prawns", 150, 100, 220),
    C("rice_white", 150, 90, 240),
    C("bell_pepper", 60, 40, 90),
    C("tomato_puree", 50, 35, 80),
    C("mustard_oil", 7, 5, 11, scalable=False),
), "Sear prawns 90 seconds a side, set aside; build the masala, return prawns "
   "for the last minute so they stay tender.",
   cuisines=("indian",), tags=("quick",))

# ==========================================================================
# LUNCH / DINNER - Continental / Mediterranean / Asian
# ==========================================================================

_t("grilled_chicken_quinoa", "Grilled Chicken, Quinoa & Roast Veg",
   ("lunch", "dinner"), (
    C("chicken_breast", 150, 100, 230),
    C("quinoa", 180, 120, 280),
    C("broccoli", 100, 70, 150),
    C("bell_pepper", 70, 50, 100),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Marinate chicken in lemon, garlic and herbs; grill 6 minutes a side. Roast "
   "vegetables at 200C and serve over quinoa.",
   cuisines=("continental",), tags=("high-protein", "meal-prep"))

_t("pasta_primavera", "Whole-Wheat Pasta Primavera", ("lunch", "dinner"), (
    C("pasta_ww", 200, 140, 320),
    C("mixed_veg", 140, 100, 200),
    C("tomato_puree", 80, 60, 120),
    C("cheese", 20, 12, 35),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Toss al dente pasta through a garlic-tomato sauce with sauteed vegetables; "
   "finish with grated cheese and basil.",
   cuisines=("continental",))

_t("tofu_stirfry_rice", "Tofu & Vegetable Stir-Fry with Brown Rice",
   ("lunch", "dinner"), (
    C("tofu", 170, 120, 260),
    C("rice_brown", 160, 100, 260),
    C("broccoli", 90, 60, 130),
    C("carrot", 60, 40, 90),
    C("soy_sauce", 12, 8, 18, scalable=False),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Press and cube tofu, sear until golden, remove; stir-fry vegetables on high "
   "heat, return tofu with soy-ginger sauce.",
   cuisines=("asian",), tags=("vegan", "high-protein"))

_t("salmon_potato_greens", "Pan-Seared Salmon with Potatoes & Greens",
   ("lunch", "dinner"), (
    C("salmon", 140, 100, 200),
    C("potato", 180, 120, 280),
    C("spinach", 100, 70, 150),
    C("olive_oil", 8, 5, 12, scalable=False),
    C("lemon", 10, 6, 15, scalable=False),
), "Sear salmon skin-side down 4 minutes, flip for 2. Serve with herbed boiled "
   "potatoes and garlic-wilted spinach.",
   cuisines=("continental",), tags=("omega-3",))

_t("chickpea_salad_bowl", "Mediterranean Chickpea Salad Bowl",
   ("lunch", "dinner", "snack"), (
    C("chickpeas", 180, 130, 280),
    C("cucumber", 90, 60, 130),
    C("tomato", 90, 60, 130),
    C("lettuce", 60, 40, 90),
    C("olive_oil", 10, 6, 14, scalable=False),
    C("tahini", 15, 10, 25),
), "Toss chickpeas and chopped salad with a lemon-tahini dressing; rest 10 "
   "minutes before eating.",
   cuisines=("mediterranean",), tags=("no-cook", "high-fibre"))

_t("falafel_bowl", "Falafel Bowl with Hummus", ("lunch", "dinner"), (
    C("chickpeas", 160, 120, 250),
    C("pita", 60, 40, 120),
    C("hummus", 50, 35, 80),
    C("lettuce", 70, 50, 100),
    C("tomato", 70, 50, 100),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Blitz soaked chickpeas with herbs and spices, shape and air-fry at 190C for "
   "14 minutes. Serve in pita with hummus and salad.",
   cuisines=("mediterranean",))

_t("greek_chicken_salad", "Greek Chicken Salad", ("lunch", "dinner"), (
    C("chicken_breast", 150, 100, 230),
    C("lettuce", 80, 60, 120),
    C("cucumber", 90, 60, 130),
    C("tomato", 90, 60, 130),
    C("cheese", 30, 20, 45),
    C("olive_oil", 10, 6, 14, scalable=False),
), "Grill oregano-marinated chicken, slice over salad with feta-style cheese and "
   "a red-wine vinaigrette.",
   cuisines=("mediterranean",), tags=("high-protein", "low-carb"))

_t("lentil_soup_bread", "Lentil Soup with Crusty Bread", ("lunch", "dinner"), (
    C("lentils_brown", 220, 160, 340),
    C("bread_wholewheat", 60, 30, 90),
    C("carrot", 70, 50, 100),
    C("onion", 45, 30, 65),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Sweat onion and carrot, add lentils, cumin and stock; simmer 25 minutes and "
   "blend half for body.",
   cuisines=("mediterranean",), tags=("budget", "comfort"))

_t("burrito_bowl", "Rajma Burrito Bowl", ("lunch", "dinner"), (
    C("rajma", 170, 120, 260),
    C("rice_brown", 150, 100, 240),
    C("bell_pepper", 70, 50, 100),
    C("tomato", 70, 50, 100),
    C("cheese", 20, 12, 30),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Layer rice, spiced beans, charred peppers and fresh salsa; top with cheese "
   "and a squeeze of lime.",
   cuisines=("continental",))

_t("tofu_noodles", "Tofu Rice Noodles with Greens", ("lunch", "dinner"), (
    C("tofu", 160, 110, 240),
    C("rice_noodles", 180, 120, 280),
    C("cabbage", 90, 60, 130),
    C("carrot", 60, 40, 90),
    C("soy_sauce", 12, 8, 18, scalable=False),
    C("mustard_oil", 8, 5, 12, scalable=False),
), "Soak noodles, stir-fry tofu and vegetables on high heat, toss everything "
   "with soy, garlic and a splash of vinegar.",
   cuisines=("asian",), tags=("vegan",))

_t("chicken_fried_rice", "Chicken & Egg Brown Fried Rice", ("lunch", "dinner"), (
    C("chicken_breast", 130, 90, 200),
    C("rice_brown", 170, 110, 260),
    C("egg", 50, 50, 100),
    C("mixed_veg", 100, 70, 150),
    C("soy_sauce", 12, 8, 18, scalable=False),
    C("mustard_oil", 8, 5, 12, scalable=False),
), "Use cold cooked rice. Scramble egg, sear chicken, stir-fry vegetables, then "
   "toss everything on the highest heat for 2 minutes.",
   cuisines=("asian",), tags=("high-protein", "leftovers"))

_t("miso_tempeh_rice", "Glazed Tempeh with Rice & Greens", ("lunch", "dinner"), (
    C("tempeh", 130, 90, 190),
    C("rice_brown", 160, 100, 250),
    C("green_beans", 100, 70, 140),
    C("soy_sauce", 12, 8, 18, scalable=False),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Steam tempeh 8 minutes to soften, pan-glaze with soy, ginger and a little "
   "jaggery; serve with rice and blanched beans.",
   cuisines=("asian",), tags=("vegan", "high-protein"))

_t("tuna_salad_toast", "Tuna Salad on Toast", ("lunch", "snack"), (
    C("tuna_canned", 120, 80, 180),
    C("bread_wholewheat", 60, 30, 90),
    C("lettuce", 60, 40, 90),
    C("cucumber", 70, 50, 100),
    C("olive_oil", 8, 5, 12, scalable=False),
), "Mix drained tuna with lemon, olive oil, herbs and diced cucumber; pile onto "
   "toasted bread with leaves.",
   cuisines=("continental",), tags=("quick", "high-protein"))

# ==========================================================================
# SNACKS
# ==========================================================================

_t("fruit_nuts", "Fruit & Nut Plate", ("snack",), (
    C("apple", 140, 90, 200),
    C("almonds", 18, 10, 30),
    C("walnuts", 10, 6, 18),
), "Slice the fruit and pair with a small handful of nuts.",
   cuisines=("indian", "continental", "mediterranean", "asian"),
   tags=("no-cook",))

_t("roasted_chana_snack", "Roasted Chana & Chai", ("snack",), (
    C("roasted_chana", 40, 25, 65),
    C("milk_toned", 120, 80, 180),
), "Dry-roast chana with a pinch of chaat masala; serve with light tea.",
   cuisines=("indian",), tags=("budget", "no-cook"))

_t("yogurt_berries", "Yogurt with Berries & Seeds", ("snack",), (
    C("greek_yogurt", 150, 100, 220),
    C("berries", 70, 45, 110),
    C("pumpkin_seeds", 12, 8, 20),
), "Spoon berries and seeds over chilled yogurt.",
   cuisines=("continental",), tags=("no-cook", "high-protein"))

_t("boiled_eggs_snack", "Boiled Eggs with Black Pepper", ("snack",), (
    C("egg", 100, 50, 150),
    C("cucumber", 80, 50, 120),
), "Hard-boil 8 minutes, cool in water, season with pepper and salt.",
   cuisines=("indian", "continental"), tags=("high-protein", "quick"))

_t("makhana_roast", "Ghee-Roasted Makhana", ("snack",), (
    C("makhana", 25, 15, 40),
    C("ghee", 5, 3, 8, scalable=False),
    C("peanuts", 12, 8, 20),
), "Roast makhana in ghee on low heat 6 minutes until crisp; toss with peanuts "
   "and rock salt.",
   cuisines=("indian",), tags=("light",))

_t("pb_apple", "Apple Slices with Peanut Butter", ("snack",), (
    C("apple", 150, 100, 210),
    C("peanut_butter", 22, 14, 35),
), "Slice apple into rounds and spread with peanut butter.",
   cuisines=("continental",), tags=("no-cook",))

_t("buttermilk_nuts", "Masala Buttermilk with Almonds", ("snack",), (
    C("buttermilk", 220, 150, 300),
    C("almonds", 18, 10, 28),
), "Whisk curd with cold water, roasted cumin, black salt and coriander.",
   cuisines=("indian",), tags=("cooling", "no-cook"))

_t("hummus_veg", "Hummus with Vegetable Sticks", ("snack",), (
    C("hummus", 60, 40, 95),
    C("carrot", 90, 60, 130),
    C("cucumber", 90, 60, 130),
), "Cut vegetables into batons and serve with hummus.",
   cuisines=("mediterranean",), tags=("no-cook",))

_t("paneer_tikka_snack", "Paneer Tikka Cubes", ("snack",), (
    C("paneer", 90, 60, 130),
    C("bell_pepper", 70, 50, 100),
    C("curd", 40, 25, 60),
    C("mustard_oil", 5, 3, 8, scalable=False),
), "Marinate paneer and peppers in spiced curd for 20 minutes, then grill or "
   "air-fry 10 minutes at 200C.",
   cuisines=("indian",), tags=("high-protein",))

_t("protein_shake", "Milk Protein Shake", ("snack",), (
    C("whey_protein", 30, 20, 40),
    C("milk_toned", 250, 180, 320),
    C("banana", 90, 60, 130),
), "Blend everything with ice until smooth. Use water instead of milk for a "
   "lighter version.",
   cuisines=("continental",), tags=("high-protein", "post-workout"))

_t("trail_mix", "Seed & Nut Trail Mix", ("snack",), (
    C("almonds", 15, 10, 25),
    C("sunflower_seeds", 12, 8, 20),
    C("dates", 24, 16, 40),
), "Mix and portion into a small container. Keep the portion measured.",
   cuisines=("continental", "mediterranean"), tags=("no-cook", "portable"))

_t("sprout_salad_snack", "Sprout & Cucumber Salad", ("snack",), (
    C("sprouts_moong", 120, 80, 180),
    C("cucumber", 90, 60, 130),
    C("lemon", 10, 6, 14, scalable=False),
    C("peanuts", 12, 8, 20),
), "Toss steamed sprouts with cucumber, lemon and roasted peanuts.",
   cuisines=("indian",), tags=("no-cook", "budget"))

_t("banana_milk", "Banana with Warm Milk", ("snack",), (
    C("banana", 118, 90, 160),
    C("milk_toned", 220, 150, 300),
    C("flax_seeds", 10, 6, 16),
), "Warm the milk with a pinch of cinnamon and serve alongside the banana.",
   cuisines=("indian", "continental"), tags=("no-cook",))

_t("guava_chaat", "Guava Chaat", ("snack",), (
    C("guava", 180, 120, 260),
    C("peanuts", 15, 10, 25),
    C("lemon", 8, 5, 12, scalable=False),
), "Dice guava, sprinkle chaat masala and lemon, top with roasted peanuts.",
   cuisines=("indian",), tags=("no-cook", "budget"))


TEMPLATES: Dict[str, MealTemplate] = {t.id: t for t in _T}


def templates_for_slot(slot: str) -> List[MealTemplate]:
    return [t for t in _T if slot in t.slots]


def all_templates() -> List[MealTemplate]:
    return list(_T)
