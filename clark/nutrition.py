"""Calorie and diet maths (no network): daily targets and tidy, checked food estimates."""
from __future__ import annotations

ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "active": 1.725, "very_active": 1.9}
ACTIVITY_WORDS = {"little": "sedentary", "none": "sedentary", "desk": "sedentary", "lightly": "light",
                  "moderately": "moderate", "very active": "very_active", "veryactive": "very_active",
                  "athlete": "very_active"}
GOALS = {"lose": -500, "maintain": 0, "gain": 400}
GOAL_WORDS = {"lose weight": "lose", "weight loss": "lose", "fat loss": "lose", "cut": "lose",
              "gain weight": "gain", "bulk": "gain", "muscle": "gain", "weight gain": "gain",
              "fit": "maintain", "stay": "maintain", "maintenance": "maintain"}
DIETS = ("vegetarian", "non-vegetarian", "eggetarian", "vegan")
DIET_WORDS = {"veg": "vegetarian", "nonveg": "non-vegetarian", "non veg": "non-vegetarian",
              "non-veg": "non-vegetarian", "egg": "eggetarian", "meat": "non-vegetarian"}
DISCLAIMER = ("These are estimates, not medical advice. If you have a health condition, are pregnant, "
              "or take medicine, check your plan with a doctor or dietitian.")

FOOD_SCHEMA = {
    "type": "object",
    "properties": {
        "is_food": {"type": "boolean"},
        "dish": {"type": "string"},
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "portion": {"type": "string"},
            "calories": {"type": "number"}, "protein_g": {"type": "number"},
            "carbs_g": {"type": "number"}, "fat_g": {"type": "number"}},
            "required": ["name", "portion", "calories", "protein_g", "carbs_g", "fat_g"]}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "notes": {"type": "string"},
    },
    "required": ["is_food", "dish", "items", "confidence", "notes"],
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "meals": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "time": {"type": "string"},
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "food": {"type": "string"}, "quantity": {"type": "string"},
                "calories": {"type": "number"}, "protein_g": {"type": "number"},
                "carbs_g": {"type": "number"}, "fat_g": {"type": "number"}},
                "required": ["food", "quantity", "calories", "protein_g", "carbs_g", "fat_g"]}}},
            "required": ["name", "time", "items"]}},
        "tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "meals", "tips"],
}


def _number(value, low: float, high: float, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Please give a number for {label}.") from None
    if not low <= number <= high:
        raise ValueError(f"{label.capitalize()} should be between {low:g} and {high:g}.")
    return number


def clean_profile(raw: dict) -> dict:
    """Checks what the user told us and returns a tidy profile (raises ValueError with advice)."""
    age = _number(raw.get("age"), 1, 110, "age")
    if age < 18:
        raise ValueError("I only plan diets for adults. For under 18, please ask a doctor or dietitian.")
    sex = str(raw.get("sex", "")).strip().lower()
    sex = {"m": "male", "man": "male", "f": "female", "woman": "female"}.get(sex, sex)
    if sex not in ("male", "female"):
        raise ValueError("Please say male or female (the calorie formula needs it).")
    activity = str(raw.get("activity", "light")).strip().lower().replace(" ", "_")
    activity = ACTIVITY_WORDS.get(activity.replace("_", " "), activity)
    if activity not in ACTIVITY:
        raise ValueError("Activity should be sedentary, light, moderate, active or very_active.")
    goal = str(raw.get("goal", "maintain")).strip().lower()
    goal = GOAL_WORDS.get(goal, goal)
    if goal not in GOALS:
        raise ValueError("Goal should be lose, maintain or gain.")
    diet = str(raw.get("diet", "vegetarian")).strip().lower()
    diet = DIET_WORDS.get(diet, diet)
    if diet not in DIETS:
        raise ValueError("Diet should be vegetarian, non-vegetarian, eggetarian or vegan.")
    text = lambda key, default="": " ".join(str(raw.get(key) or default).split())[:300]
    return {"age": int(age), "sex": sex, "height_cm": _number(raw.get("height_cm"), 120, 230, "height in cm"),
            "weight_kg": _number(raw.get("weight_kg"), 30, 300, "weight in kg"), "activity": activity,
            "goal": goal, "diet": diet, "cuisine": text("cuisine", "Indian"), "avoid": text("avoid"),
            "health_notes": text("health_notes")}


def bmi(profile: dict) -> float:
    return round(profile["weight_kg"] / (profile["height_cm"] / 100) ** 2, 1)


def bmr(profile: dict) -> float:
    """Mifflin-St Jeor resting energy use, in calories a day."""
    return (10 * profile["weight_kg"] + 6.25 * profile["height_cm"] - 5 * profile["age"]
            + (5 if profile["sex"] == "male" else -161))


def targets(profile: dict) -> dict:
    """Daily calories and macros for the goal, never below a safe minimum."""
    resting = bmr(profile)
    burn = resting * ACTIVITY[profile["activity"]]
    goal, notes = profile["goal"], []
    if goal == "lose" and bmi(profile) < 18.5:
        goal = "maintain"
        notes.append("Your BMI is already low, so I'm planning to maintain, not cut. Please see a doctor "
                     "before losing weight.")
    calories = burn + GOALS[goal]
    if goal == "lose":
        calories = max(calories, burn * 0.75)             # never cut more than a quarter
    floor = 1500 if profile["sex"] == "male" else 1200
    if calories < floor:
        calories = floor
        notes.append(f"I kept it at {floor} calories, the lowest I'll plan without a doctor.")
    calories = int(round(calories / 10) * 10)
    protein = round(min(profile["weight_kg"] * (1.2 if goal == "maintain" else 1.6), calories * 0.35 / 4))
    fat = round(calories * 0.27 / 9)
    carbs = max(0, round((calories - protein * 4 - fat * 9) / 4))
    return {"bmr": round(resting), "burn": round(burn), "calories": calories, "protein_g": protein,
            "carbs_g": carbs, "fat_g": fat, "goal": goal, "notes": notes, "bmi": bmi(profile)}


def _amount(value, high: float) -> float:
    try:
        return round(max(0.0, min(float(value), high)), 1)
    except (TypeError, ValueError):
        return 0.0


def totals(items: list[dict]) -> dict:
    keys = ("calories", "protein_g", "carbs_g", "fat_g")
    return {k: round(sum(i.get(k, 0) for i in items), 1) for k in keys}


def clean_estimate(raw: dict) -> dict:
    """Tidies a food estimate from the model: sane numbers, and totals worked out here."""
    items = []
    for item in raw.get("items") or []:
        items.append({"name": str(item.get("name", "food"))[:80], "portion": str(item.get("portion", ""))[:80],
                      "calories": _amount(item.get("calories"), 3000), "protein_g": _amount(item.get("protein_g"), 300),
                      "carbs_g": _amount(item.get("carbs_g"), 500), "fat_g": _amount(item.get("fat_g"), 300)})
    is_food = bool(raw.get("is_food", True)) and bool(items)
    total = totals(items)
    return {"is_food": is_food, "dish": str(raw.get("dish") or (items[0]["name"] if items else ""))[:100],
            "items": items, "total": total, "confidence": raw.get("confidence") if raw.get("confidence") in
            ("low", "medium", "high") else "medium", "notes": str(raw.get("notes", ""))[:400],
            "disclaimer": DISCLAIMER}


def clean_plan(raw: dict, target_calories: float) -> dict:
    meals, day = [], []
    for meal in raw.get("meals") or []:
        items = [{"food": str(i.get("food", ""))[:80], "quantity": str(i.get("quantity", ""))[:60],
                  "calories": _amount(i.get("calories"), 3000), "protein_g": _amount(i.get("protein_g"), 300),
                  "carbs_g": _amount(i.get("carbs_g"), 500), "fat_g": _amount(i.get("fat_g"), 300)}
                 for i in meal.get("items") or [] if str(i.get("food", "")).strip()]
        if items:
            meals.append({"name": str(meal.get("name", "Meal"))[:40], "time": str(meal.get("time", ""))[:20],
                          "items": items, "total": totals(items)})
            day += items
    total = totals(day)
    off = abs(total["calories"] - target_calories) / target_calories if target_calories else 0
    return {"summary": str(raw.get("summary", ""))[:500], "meals": meals,
            "tips": [str(t)[:200] for t in (raw.get("tips") or [])][:6], "total": total,
            "target_calories": round(target_calories), "close": bool(meals) and off <= 0.12,
            "disclaimer": DISCLAIMER}
