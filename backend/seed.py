"""Idempotent MongoDB bootstrap for Pyrex curriculum, competitive events, and demo guild ecosystem.

No static/hardcoded quiz questions live here:
- Curriculum chapters & dynamic lesson slots are synced from the active study material PDF
  via `curriculum_pdf.ensure_curriculum_synced(db)`.
- Competitive event metadata is seeded without fixed questions; fresh curriculum-grounded
  questions are generated dynamically whenever a learner enters an event arena.
"""

import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.database import Database

from auth import hash_password
from curriculum_pdf import ensure_curriculum_synced
from database import get_next_sequence
from models import (
    CommunityPostDoc,
    EventDoc,
    EventEntryDoc,
    UserDoc,
)
from xp_service import grant_xp_in_session, run_in_transaction

# Competitive Event metadata ONLY — questions are dynamically generated from the active curriculum!
EVENTS_METADATA_SEED: list[dict[str, Any]] = [
    {
        "id": 1,
        "slug": "python-blitz-arena",
        "title": "Python Quiz Blitz Arena",
        "category": "Python Quiz Blitz",
        "description": "Race the clock through 5 fresh curriculum-driven fundamentals & syntax challenges. Earn bonus XP and the rare Starlight Cloak!",
        "difficulty": "Beginner",
        "time_limit_seconds": 120,
        "xp_reward": 90,
        "reward_cosmetic_id": "starlight_cloak",
        "theme_color": "#6366F1",
        "status": "live",
        "question_count": 5,
        "target_chapters": [1],
        "question_types": ["mcq", "fill_blank", "output_prediction"],
    },
    {
        "id": 2,
        "slug": "weekly-control-flow-gauntlet",
        "title": "Weekly Control-Flow Gauntlet",
        "category": "Weekly Sprint",
        "description": "Conquer dynamically generated loop, fundamentals, and trace challenges from your uploaded modules to claim the Epic Syntax Visor gadget!",
        "difficulty": "Intermediate",
        "time_limit_seconds": 150,
        "xp_reward": 120,
        "reward_cosmetic_id": "cyber_visor",
        "theme_color": "#06B6D4",
        "status": "live",
        "question_count": 4,
        "target_chapters": [2, 4],
        "question_types": ["mcq", "output_prediction", "fill_blank", "debugging"],
    },
    {
        "id": 3,
        "slug": "data-structures-relic-hunt",
        "title": "Data Structures Relic Hunt",
        "category": "Timed Challenge",
        "description": "Solve freshly forged list, set, tuple, string, and dictionary puzzles from the uploaded syllabus to earn the Legendary Serpent Circlet!",
        "difficulty": "Intermediate+",
        "time_limit_seconds": 150,
        "xp_reward": 140,
        "reward_cosmetic_id": "serpent_crown",
        "theme_color": "#F59E0B",
        "status": "live",
        "question_count": 4,
        "target_chapters": [3, 5, 6, 7, 8],
        "question_types": ["mcq", "fill_blank", "output_prediction", "debugging"],
    },
    {
        "id": 4,
        "slug": "oop-champion-trial",
        "title": "Python Mastery & Functions Trial",
        "category": "Special Learning Challenge",
        "description": "Face freshly generated high-level challenges from your uploaded Python modules (strings, dictionaries, functions) to win the Astral Lantern gadget!",
        "difficulty": "Advanced",
        "time_limit_seconds": 180,
        "xp_reward": 160,
        "reward_cosmetic_id": "astral_lantern",
        "theme_color": "#A855F7",
        "status": "live",
        "question_count": 4,
        "target_chapters": [7, 8, 9],
        "question_types": ["mcq", "output_prediction", "fill_blank", "code"],
    },
]

DEMO_LEARNERS = [
    {
        "email": "aria.rune@pyrex.guild",
        "username": "AriaRune",
        "character_class": "mage",
        "avatar_color": "#A855F7",
        "xp": 980,
        "weekly_xp": 340,
        "streak": 14,
        "assessed_level": 4,
        "event_scores": [(1, 100, 5, 42), (2, 100, 4, 58), (4, 100, 4, 71)],
    },
    {
        "email": "kael.blade@pyrex.guild",
        "username": "KaelBlade",
        "character_class": "swordmaster",
        "avatar_color": "#EF4444",
        "xp": 740,
        "weekly_xp": 290,
        "streak": 9,
        "assessed_level": 3,
        "event_scores": [(1, 80, 4, 51), (2, 100, 4, 65)],
    },
    {
        "email": "mira.fang@pyrex.guild",
        "username": "MiraFang",
        "character_class": "beast_tamer",
        "avatar_color": "#22C55E",
        "xp": 560,
        "weekly_xp": 245,
        "streak": 7,
        "assessed_level": 3,
        "event_scores": [(1, 80, 4, 60), (3, 100, 4, 63)],
    },
    {
        "email": "sora.mender@pyrex.guild",
        "username": "SoraMender",
        "character_class": "healer",
        "avatar_color": "#06B6D4",
        "xp": 410,
        "weekly_xp": 190,
        "streak": 5,
        "assessed_level": 2,
        "event_scores": [(1, 60, 3, 68), (3, 75, 3, 84)],
    },
    {
        "email": "finn.wayfarer@pyrex.guild",
        "username": "FinnWayfarer",
        "character_class": "wanderer",
        "avatar_color": "#FF9600",
        "xp": 260,
        "weekly_xp": 150,
        "streak": 4,
        "assessed_level": 2,
        "event_scores": [(1, 60, 3, 79)],
    },
]

DEMO_COMMUNITY_POSTS = [
    {
        "username": "AriaRune",
        "character_class": "mage",
        "tag": "Strategy",
        "title": "How I aced the Level 4 Recursion & OOP Star Trial",
        "body": "Always write the base case on line 1 of your recursive function before anything else! That stopped my stack overflows immediately and got Pip to Astral Sovereign.",
    },
    {
        "username": "KaelBlade",
        "character_class": "swordmaster",
        "tag": "Showcase",
        "title": "Unlocked the Syntax Visor in Weekly Control-Flow Gauntlet!",
        "body": "Finished all 4 slicing and loop questions in 65 seconds. Equipped the visor on my Steel Duelist in the Evolution Locker—looks epic!",
    },
    {
        "username": "MiraFang",
        "character_class": "beast_tamer",
        "tag": "Tips",
        "title": "Quick tip: dicts vs sets when deduplicating relics",
        "body": "If you only need unique items, `set(relics)` is O(1) lookup and strips duplicates cleanly. Saved me tons of time in the Level 3 Milestone!",
    },
    {
        "username": "SoraMender",
        "character_class": "healer",
        "tag": "Question",
        "title": "Best mental model for `continue` vs `break` in nested loops?",
        "body": "Remember both only affect the innermost loop they sit inside. If you want to skip one value, reach for `continue`; if you found your target, use `break`.",
    },
]


def seed_curriculum(db: Database[dict[str, Any]]) -> None:
    """Sync the curriculum from backend/content/curriculum.pdf (or baseline syllabus notes)."""
    ensure_curriculum_synced(db)


def seed_events(db: Database[dict[str, Any]]) -> None:
    """Seed/upgrade competitive event metadata idempotently (questions are generated dynamically)."""
    for ev in EVENTS_METADATA_SEED:
        doc = EventDoc(
            id=ev["id"],
            slug=ev["slug"],
            title=ev["title"],
            category=ev["category"],
            description=ev["description"],
            difficulty=ev["difficulty"],
            time_limit_seconds=ev["time_limit_seconds"],
            xp_reward=ev["xp_reward"],
            reward_cosmetic_id=ev["reward_cosmetic_id"],
            theme_color=ev["theme_color"],
            status=ev["status"],
            question_count=ev["question_count"],
            target_chapters=list(ev["target_chapters"]),
            question_types=list(ev["question_types"]),
            questions=[],
        )
        db["events"].replace_one({"id": doc.id}, doc.model_dump(), upsert=True)


def seed_demo_ecosystem(db: Database[dict[str, Any]]) -> None:
    """Seed realistic guild learners, XP history, event entries, and community posts once."""
    if os.getenv("PYREX_SKIP_DEMO_SEED", "").lower() in ("1", "true", "yes"):
        return
    if os.getenv("PYREX_ENV", "development").strip().lower() == "production":
        return

    now = datetime.now(timezone.utc)
    username_to_id: dict[str, int] = {}

    for idx, learner in enumerate(DEMO_LEARNERS):
        existing_u = db["users"].find_one({"email": learner["email"]}, {"id": 1})
        if existing_u is not None:
            username_to_id[learner["username"]] = int(existing_u["id"])
            continue

        # Generate unique unguessable password per NPC demo account
        demo_pw_hash = hash_password(secrets.token_urlsafe(32))
        user_id = get_next_sequence(db, "users")

        user_doc = UserDoc(
            id=user_id,
            email=learner["email"],
            username=learner["username"],
            hashed_password=demo_pw_hash,
            xp=0,
            streak=learner["streak"],
            avatar_color=learner["avatar_color"],
            character_class=learner["character_class"],
            skill_self_rating="skilled",
            assessed_level=learner["assessed_level"],
            assessment_completed=True,
            assessment_score=6,
            unlocked_cosmetics=["emerald_scarf", "starlight_cloak"],
            equipped_cosmetics=["starlight_cloak"] if idx < 2 else ["emerald_scarf"],
            created_at=now - timedelta(days=14 - idx),
        )
        older_xp = max(0, learner["xp"] - learner["weekly_xp"])
        tx_old_id_holder: list[int] = []
        tx_week_id_holder: list[int] = []

        def _seed_learner_tx(sess) -> None:
            db["users"].insert_one(user_doc.model_dump(), session=sess)
            if older_xp > 0:
                grant_xp_in_session(
                    db,
                    sess,
                    user_id=user_id,
                    raw_amount=older_xp,
                    source="lesson",
                    reference_id="historical",
                    idempotency_key=f"seed:{user_id}:historical",
                    description="Completed Python quests",
                    counts_for_weekly=True,
                    apply_daily_cap=False,
                    created_at=now - timedelta(days=12),
                    tx_id_holder=tx_old_id_holder,
                )
            if learner["weekly_xp"] > 0:
                grant_xp_in_session(
                    db,
                    sess,
                    user_id=user_id,
                    raw_amount=learner["weekly_xp"],
                    source="event",
                    reference_id="weekly_quests",
                    idempotency_key=f"seed:{user_id}:weekly",
                    description="Weekly arena & quest XP",
                    counts_for_weekly=True,
                    apply_daily_cap=False,
                    created_at=now - timedelta(days=1, hours=idx * 2),
                    tx_id_holder=tx_week_id_holder,
                )

        try:
            run_in_transaction(db, _seed_learner_tx)
        except Exception:
            refetched = db["users"].find_one({"email": learner["email"]}, {"id": 1})
            if refetched is not None:
                username_to_id[learner["username"]] = int(refetched["id"])
            continue
        username_to_id[learner["username"]] = user_id

        for event_id, score, correct_cnt, time_sec in learner["event_scores"]:
            ev = next((e for e in EVENTS_METADATA_SEED if e["id"] == event_id), None)
            total_q = int(ev["question_count"]) if ev else 4
            entry = EventEntryDoc(
                event_id=event_id,
                user_id=user_id,
                score=score,
                correct_count=correct_cnt,
                total_questions=total_q,
                time_taken_seconds=time_sec,
                xp_awarded=ev["xp_reward"] if ev else 80,
                reward_cosmetic_id=ev["reward_cosmetic_id"] if ev else None,
                submitted_at=now - timedelta(hours=6 + idx * 3),
            )
            db["event_entries"].replace_one(
                {"event_id": event_id, "user_id": user_id},
                entry.model_dump(),
                upsert=True,
            )

    if db["community_posts"].count_documents({}) == 0:
        demo_ids = list(username_to_id.values())
        for idx, post_data in enumerate(DEMO_COMMUNITY_POSTS):
            author_id = username_to_id.get(post_data["username"], 0)
            if author_id == 0:
                u = db["users"].find_one({"username": post_data["username"]}, {"id": 1})
                author_id = int(u["id"]) if u else 0
            # Use actual demo learner IDs (never fake 1001+ IDs that collide with real signups)
            likers = [uid for uid in demo_ids if uid != author_id][: max(1, 4 - idx)]
            post = CommunityPostDoc(
                id=get_next_sequence(db, "community_posts"),
                user_id=author_id,
                username=post_data["username"],
                character_class=post_data["character_class"],
                title=post_data["title"],
                body=post_data["body"],
                tag=post_data["tag"],
                liked_by=likers,
                created_at=now - timedelta(hours=(idx + 1) * 7),
            )
            db["community_posts"].insert_one(post.model_dump())
