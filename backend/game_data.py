"""Core RPG progression rules, character classes, mascot lore, cosmetics, achievements, and assessment bank."""

from typing import Any

# ---------------------------------------------------------------------------
# Character Classes (4 classes + Wanderer "Char for All" option)
# ---------------------------------------------------------------------------

CHARACTER_CLASSES: dict[str, dict[str, Any]] = {
    "mage": {
        "id": "mage",
        "name": "Mage",
        "title": "Arcane Codemancer",
        "is_common": False,
        "personality": "Analytical, curious, and relentlessly inventive.",
        "description": "Channels pure algorithmic energy to weave elegant expressions, recursion, and clean abstractions.",
        "theme_color": "#A855F7",
        "accent_color": "#C084FC",
        "trait": "+Precision & Arcane Logic",
        "stages": [
            {"stage": 1, "name": "Apprentice Scribe", "min_xp": 0, "aura": "Faint Violet Spark", "power_bonus": "Syntax Sight"},
            {"stage": 2, "name": "Rune Weaver", "min_xp": 200, "aura": "Orbiting Sigils", "power_bonus": "Control Flow Weaving"},
            {"stage": 3, "name": "Astral Arcanist", "min_xp": 500, "aura": "Starlight Conduit", "power_bonus": "Data Structure Conjuring"},
            {"stage": 4, "name": "Grand Pyromancer", "min_xp": 950, "aura": "Celestial Crown Flame", "power_bonus": "Master of Recursive Realms"},
        ],
    },
    "swordmaster": {
        "id": "swordmaster",
        "name": "Swordmaster",
        "title": "Blade of Logic",
        "is_common": False,
        "personality": "Bold, disciplined, and relentless under pressure.",
        "description": "Slices through complex loops, edge cases, and timed coding duels with razor-sharp precision.",
        "theme_color": "#EF4444",
        "accent_color": "#F87171",
        "trait": "+Speed & Duel Focus",
        "stages": [
            {"stage": 1, "name": "Iron Squire", "min_xp": 0, "aura": "Tempered Edge", "power_bonus": "Clean Cuts"},
            {"stage": 2, "name": "Steel Duelist", "min_xp": 200, "aura": "Crimson Slash", "power_bonus": "Loop Parrying"},
            {"stage": 3, "name": "Blade Vanguard", "min_xp": 500, "aura": "Blazing Katana", "power_bonus": "Algorithmic Strike"},
            {"stage": 4, "name": "Sovereign Ronin", "min_xp": 950, "aura": "Solar Eclipse Blade", "power_bonus": "Unbroken Execution"},
        ],
    },
    "beast_tamer": {
        "id": "beast_tamer",
        "name": "Beast Tamer",
        "title": "Python Whisperer",
        "is_common": False,
        "personality": "Adventurous, wild-hearted, and deeply attuned to spirit creatures.",
        "description": "Commands wild data structures and bonds effortlessly with Pip the spiritual owl to tame unruly bugs.",
        "theme_color": "#22C55E",
        "accent_color": "#4ADE80",
        "trait": "+Spirit Bond & Mastery",
        "stages": [
            {"stage": 1, "name": "Trail Scout", "min_xp": 0, "aura": "Verdant Trail", "power_bonus": "Tracker's Instinct"},
            {"stage": 2, "name": "Fang Handler", "min_xp": 200, "aura": "Emerald Pack", "power_bonus": "Loop Herding"},
            {"stage": 3, "name": "Serpent Warden", "min_xp": 500, "aura": "Ancient Python Crest", "power_bonus": "Collection Command"},
            {"stage": 4, "name": "Primeval Sovereign", "min_xp": 950, "aura": "Spirit Beast Halo", "power_bonus": "Apex Tamer"},
        ],
    },
    "healer": {
        "id": "healer",
        "name": "Healer",
        "title": "Debugger Sage",
        "is_common": False,
        "personality": "Calm, patient, and luminous in the face of broken code.",
        "description": "Restores shattered programs, mends tracebacks, and shields allies from infinite loops and runtime curses.",
        "theme_color": "#06B6D4",
        "accent_color": "#22D3EE",
        "trait": "+Clarity & Error Shield",
        "stages": [
            {"stage": 1, "name": "Herb Novice", "min_xp": 0, "aura": "Soft Cyan Glow", "power_bonus": "Error Soothing"},
            {"stage": 2, "name": "Aegis Cleric", "min_xp": 200, "aura": "Barrier Ring", "power_bonus": "Traceback Clarity"},
            {"stage": 3, "name": "Luminary Mender", "min_xp": 500, "aura": "Prismatic Wings", "power_bonus": "Refactor Grace"},
            {"stage": 4, "name": "Celestial Oracle", "min_xp": 950, "aura": "Radiant Sanctuary", "power_bonus": "Immortal Codebase"},
        ],
    },
    "wanderer": {
        "id": "wanderer",
        "name": "Wanderer",
        "title": "Universal Adventurer (Char for All)",
        "is_common": True,
        "personality": "Adaptable, balanced, and free from class boundaries.",
        "description": "A versatile common hero for learners who want to forge their own path across every Python discipline.",
        "theme_color": "#FF9600",
        "accent_color": "#FBBF24",
        "trait": "+Balanced Growth",
        "stages": [
            {"stage": 1, "name": "Wayfarer", "min_xp": 0, "aura": "Amber Lantern", "power_bonus": "Open Horizon"},
            {"stage": 2, "name": "Pathbreaker", "min_xp": 200, "aura": "Guild Cloak", "power_bonus": "Steady Stride"},
            {"stage": 3, "name": "Realm Seeker", "min_xp": 500, "aura": "Golden Compass", "power_bonus": "Cross-Class Fluency"},
            {"stage": 4, "name": "Mythic Legend", "min_xp": 950, "aura": "Dawn Crown", "power_bonus": "Sovereign of Pyrex"},
        ],
    },
}

# ---------------------------------------------------------------------------
# Spiritual Mascot Evolution Arc (Pip the Chubby Spiritual Owl)
# ---------------------------------------------------------------------------

MASCOT_STAGES: list[dict[str, Any]] = [
    {
        "stage": 1,
        "name": "Dimmed Spirit",
        "min_xp": 0,
        "power_pct": 25,
        "restored_ability": "Whispered Hints",
        "story": (
            "When the Syntax Blight struck Pyrex, Pip sacrificed almost all of its ancient spiritual "
            "energy to shield you. Chubby, sleepy, and dim, it still stays by your side—waiting for "
            "your first Python spells to rekindle its spark."
        ),
        "greeting": "Save the world, adventurer! My spirit powers faded shielding you—help me regain them through Python!",
    },
    {
        "stage": 2,
        "name": "Flickering Spark",
        "min_xp": 180,
        "power_pct": 50,
        "restored_ability": "Sight of Logic",
        "story": (
            "Warm amber light pulses through Pip's feathers again! Your mastery of Python basics "
            "has awakened its Sight of Logic, letting it spot subtle bugs before they strike."
        ),
        "greeting": "Hoot! I can feel my wings warming up—keep clearing quests to break the Blight!",
    },
    {
        "stage": 3,
        "name": "Runic Guardian",
        "min_xp": 450,
        "power_pct": 75,
        "restored_ability": "Arcane Shielding",
        "story": (
            "Floating golden runes now orbit Pip's chubby silhouette. Its memory of the Ancient "
            "Interpreter is returning fast as you conquer loops and data structures."
        ),
        "greeting": "Runic resonance restored! Together we are unstoppable in dungeons and arenas alike!",
    },
    {
        "stage": 4,
        "name": "Astral Sovereign",
        "min_xp": 850,
        "power_pct": 100,
        "restored_ability": "Crown of the Interpreter",
        "story": (
            "Radiant astral wings unfurl behind Pip in full glory! The spiritual energy lost to "
            "save you has been completely restored—and Pyrex's realm stands bright once more."
        ),
        "greeting": "My ancient powers are 100% restored! You truly saved the realm of Pyrex!",
    },
]

# ---------------------------------------------------------------------------
# Cosmetics & Gadgets (Unlocked via Events & Milestones)
# ---------------------------------------------------------------------------

COSMETICS_CATALOG: dict[str, dict[str, Any]] = {
    "starlight_cloak": {
        "id": "starlight_cloak",
        "name": "Starlight Cloak",
        "slot": "clothes",
        "rarity": "Rare",
        "color": "#6366F1",
        "description": "A midnight-indigo mantle stitched with glowing constellations.",
        "source": "Python Blitz Arena",
    },
    "cyber_visor": {
        "id": "cyber_visor",
        "name": "Syntax Visor",
        "slot": "gadget",
        "rarity": "Epic",
        "color": "#06B6D4",
        "description": "Heads-up neon visor that highlights edge cases in real time.",
        "source": "Weekly Control-Flow Gauntlet",
    },
    "serpent_crown": {
        "id": "serpent_crown",
        "name": "Serpent Circlet",
        "slot": "clothes",
        "rarity": "Legendary",
        "color": "#F59E0B",
        "description": "Forged in gold for champions who conquer Data Structures Relic Hunt.",
        "source": "Data Structures Relic Hunt",
    },
    "astral_lantern": {
        "id": "astral_lantern",
        "name": "Astral Lantern",
        "slot": "gadget",
        "rarity": "Epic",
        "color": "#A855F7",
        "description": "A floating spirit-glass orb echoing Pip's restored astral flame.",
        "source": "OOP Champion Trial",
    },
    "emerald_scarf": {
        "id": "emerald_scarf",
        "name": "Wayfarer Scarf",
        "slot": "clothes",
        "rarity": "Common",
        "color": "#22C55E",
        "description": "Awarded to learners who pass the initial Skill Trial.",
        "source": "Skill Assessment Trial",
    },
}

# ---------------------------------------------------------------------------
# Achievements Catalog
# ---------------------------------------------------------------------------

ACHIEVEMENTS_CATALOG: dict[str, dict[str, str]] = {
    "chosen_hero": {
        "id": "chosen_hero",
        "title": "Oath of the Guild",
        "description": "Chose your hero class and entered the realm of Pyrex.",
        "icon": "shield",
    },
    "trial_tested": {
        "id": "trial_tested",
        "title": "Trial by Syntax",
        "description": "Completed the timed Python Skill Assessment.",
        "icon": "compass",
    },
    "first_spark": {
        "id": "first_spark",
        "title": "First Spark",
        "description": "Cleared your very first Python quest lesson.",
        "icon": "flame",
    },
    "chapter_1_master": {
        "id": "chapter_1_master",
        "title": "Fundamentals Star",
        "description": "Conquered the Level 1 Milestone Star: Python Fundamentals.",
        "icon": "star",
    },
    "chapter_2_master": {
        "id": "chapter_2_master",
        "title": "Fundamentals Master",
        "description": "Conquered the World 2 Milestone Star: Python Fundamentals.",
        "icon": "star",
    },
    "chapter_3_master": {
        "id": "chapter_3_master",
        "title": "List Forger",
        "description": "Conquered the World 3 Milestone Star: Python Lists.",
        "icon": "star",
    },
    "chapter_4_master": {
        "id": "chapter_4_master",
        "title": "Loop Sovereign",
        "description": "Conquered the World 4 Milestone Star: Python Loops.",
        "icon": "star",
    },
    "chapter_5_master": {
        "id": "chapter_5_master",
        "title": "Set Alchemist",
        "description": "Conquered the World 5 Milestone Star: Python Sets.",
        "icon": "star",
    },
    "chapter_6_master": {
        "id": "chapter_6_master",
        "title": "Tuple Guardian",
        "description": "Conquered the World 6 Milestone Star: Python Tuples.",
        "icon": "star",
    },
    "chapter_7_master": {
        "id": "chapter_7_master",
        "title": "String Weaver",
        "description": "Conquered the World 7 Milestone Star: Python Strings.",
        "icon": "star",
    },
    "chapter_8_master": {
        "id": "chapter_8_master",
        "title": "Vault Architect",
        "description": "Conquered the World 8 Milestone Star: Python Dictionaries.",
        "icon": "star",
    },
    "chapter_9_master": {
        "id": "chapter_9_master",
        "title": "Grand Interpreter",
        "description": "Conquered the World 9 Milestone Star: Python Functions.",
        "icon": "trophy",
    },
    "evolution_2": {
        "id": "evolution_2",
        "title": "First Evolution",
        "description": "Reached 200 XP and evolved your character to Stage 2.",
        "icon": "sparkles",
    },
    "mascot_awakened": {
        "id": "mascot_awakened",
        "title": "Spirit Rekindled",
        "description": "Restored Pip the penguin companion to Stage 2+ power.",
        "icon": "zap",
    },
    "arena_challenger": {
        "id": "arena_challenger",
        "title": "Arena Contender",
        "description": "Competed in a timed Pyrex Arena Event.",
        "icon": "swords",
    },
    "arena_champion": {
        "id": "arena_champion",
        "title": "Arena Champion",
        "description": "Scored 80% or higher in a competitive Pyrex Arena Event.",
        "icon": "crown",
    },
    "community_voice": {
        "id": "community_voice",
        "title": "Guild Chronicler",
        "description": "Shared your first post in the Pyrex Community Guild.",
        "icon": "message",
    },
    "streak_3": {
        "id": "streak_3",
        "title": "Flame Keeper",
        "description": "Maintained a 3-day qualifying Python learning streak.",
        "icon": "flame",
    },
    "streak_7": {
        "id": "streak_7",
        "title": "Weeklong Warrior",
        "description": "Maintained a 7-day qualifying Python learning streak.",
        "icon": "flame",
    },
    "streak_30": {
        "id": "streak_30",
        "title": "Eternal Ember",
        "description": "Maintained a 30-day qualifying Python learning streak.",
        "icon": "crown",
    },
    "daily_quest_first": {
        "id": "daily_quest_first",
        "title": "Bounty Hunter",
        "description": "Completed your first Daily Quest.",
        "icon": "compass",
    },
    "daily_sweep": {
        "id": "daily_sweep",
        "title": "Tri-Quest Champion",
        "description": "Completed all 3 Daily Quests in a single day.",
        "icon": "trophy",
    },
}

# ---------------------------------------------------------------------------
# Level & Evolution Computation Helpers
# ---------------------------------------------------------------------------

LEVEL_THRESHOLDS = [0, 100, 250, 450, 700, 1000, 1350, 1750, 2200, 2700, 3300]


def compute_level_info(xp: int) -> dict[str, int]:
    """Return character_level, current_level_xp, next_level_xp, level_progress_pct, evolution_stage, mascot_stage."""
    safe_xp = max(0, int(xp))
    level = 1
    current_floor = 0
    next_threshold = LEVEL_THRESHOLDS[1]

    for idx, floor in enumerate(LEVEL_THRESHOLDS):
        if safe_xp >= floor:
            level = idx + 1
            current_floor = floor
            if idx + 1 < len(LEVEL_THRESHOLDS):
                next_threshold = LEVEL_THRESHOLDS[idx + 1]
            else:
                next_threshold = floor + 600
        else:
            break

    span = max(1, next_threshold - current_floor)
    pct = min(100, int(((safe_xp - current_floor) / span) * 100))

    evolution_stage = 1
    for stage_idx, threshold in enumerate([0, 200, 500, 950], start=1):
        if safe_xp >= threshold:
            evolution_stage = stage_idx

    mascot_stage = 1
    for m in MASCOT_STAGES:
        if safe_xp >= m["min_xp"]:
            mascot_stage = m["stage"]

    return {
        "character_level": level,
        "current_level_xp": current_floor,
        "next_level_xp": next_threshold,
        "level_progress_pct": pct,
        "evolution_stage": evolution_stage,
        "mascot_stage": mascot_stage,
    }


def get_evolution_progress(xp: int) -> dict[str, Any]:
    """Return current evolution stage, next threshold, and percentage toward next evolution."""
    thresholds = [0, 200, 500, 950]
    safe_xp = max(0, int(xp))
    stage = 1
    for idx, t in enumerate(thresholds, start=1):
        if safe_xp >= t:
            stage = idx
    if stage >= 4:
        return {"stage": 4, "next_stage_xp": None, "progress_pct": 100}
    floor = thresholds[stage - 1]
    nxt = thresholds[stage]
    pct = min(100, int(((safe_xp - floor) / max(1, nxt - floor)) * 100))
    return {"stage": stage, "next_stage_xp": nxt, "progress_pct": pct}


# ---------------------------------------------------------------------------
# Dynamic Skill Assessment Proficiency Evaluator
# (Questions are dynamically generated from the active curriculum PDF/MongoDB)
# ---------------------------------------------------------------------------


def evaluate_dynamic_assessment(
    questions: list[Any],
    answers: dict[str, Any],
    max_level: int = 4,
) -> dict[str, Any]:
    """Evaluate true proficiency objectively from dynamically generated assessment questions.

    Supports all 5 question types (mcq, fill_blank, output_prediction, debugging, code)
    via `question_generator.grade_dynamic_question`.
    """
    from question_generator import grade_dynamic_question
    from quest_service import ensure_question_hash

    answered_count = 0
    total_correct = 0
    tier_correct = {"easy": 0, "medium": 0, "hard": 0}
    tier_total = {"easy": 0, "medium": 0, "hard": 0}
    question_results: list[dict[str, Any]] = []

    for q in questions:
        diff = q.difficulty if q.difficulty in tier_total else "medium"
        tier_total[diff] += 1
        if q.id not in answers or answers[q.id] is None:
            continue

        raw_ans = answers[q.id]
        selected_idx: int | None = None
        text_ans: str | None = None
        code_ans: str | None = None

        if isinstance(raw_ans, dict):
            selected_idx = raw_ans.get("selected_choice_index")
            text_ans = raw_ans.get("text_answer")
            code_ans = raw_ans.get("code")
            has_val = (
                selected_idx is not None
                or bool((text_ans or "").strip())
                or bool((code_ans or "").strip())
            )
        elif isinstance(raw_ans, int) and not isinstance(raw_ans, bool):
            if q.choices:
                selected_idx = raw_ans
            else:
                text_ans = str(raw_ans)
            has_val = True
        else:
            sval = str(raw_ans).strip()
            has_val = bool(sval)
            if q.question_type in ("code", "debugging"):
                code_ans = sval
            else:
                text_ans = sval

        if not has_val:
            continue

        answered_count += 1
        graded = grade_dynamic_question(
            q,
            selected_choice_index=selected_idx,
            text_answer=text_ans,
            code=code_ans,
        )
        is_correct = bool(graded["correct"])
        question_results.append(
            {
                "question_id": q.id,
                "question_type": q.question_type,
                "question_hash": ensure_question_hash(q, scope_prefix="assessment"),
                "correct": is_correct,
            }
        )
        if is_correct:
            total_correct += 1
            tier_correct[diff] += 1

    total_questions = len(questions)
    passed = answered_count >= min(5, max(1, total_questions))
    accuracy = total_correct / max(1, total_questions)
    hard_ratio = tier_correct["hard"] / max(1, tier_total["hard"]) if tier_total["hard"] else accuracy
    med_ratio = tier_correct["medium"] / max(1, tier_total["medium"]) if tier_total["medium"] else accuracy

    cap = max(1, max_level)
    if not passed or accuracy < 0.45:
        recommended_level = 1
        proficiency_label = "Novice Adventurer (Level 1 — Foundations)"
    elif accuracy >= 0.85 and hard_ratio >= 0.65:
        recommended_level = min(4, cap)
        proficiency_label = f"Arcane Veteran (Level {recommended_level} Unlocked)"
    elif accuracy >= 0.70 and med_ratio >= 0.60:
        recommended_level = min(3, cap)
        proficiency_label = f"Seasoned Coder (Level {recommended_level} Unlocked)"
    else:
        recommended_level = min(2, cap)
        proficiency_label = f"Rising Pathfinder (Level {recommended_level} Unlocked)"

    return {
        "score": total_correct,
        "total_questions": total_questions,
        "answered_count": answered_count,
        "passed": passed,
        "recommended_level": recommended_level,
        "proficiency_label": proficiency_label,
        "accuracy_pct": int(round(accuracy * 100)),
        "question_results": question_results,
    }
