import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import certifi
from dotenv import load_dotenv
from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.database import Database

# Load backend/.env without overriding already-set environment variables (e.g., pytest overrides)
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

_db_lock = threading.RLock()
_client: MongoClient[dict[str, Any]] | None = None
_database: Database[dict[str, Any]] | None = None


def get_mongodb_uri() -> str:
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri or "<username>" in uri or "<password>" in uri or "<cluster>" in uri:
        raise RuntimeError(
            "MONGODB_URI is not configured. Set a valid MongoDB Atlas connection string "
            "in backend/.env (see backend/.env.example)."
        )
    return uri


def get_mongodb_db_name() -> str:
    return os.getenv("MONGODB_DB_NAME", "pyrex").strip() or "pyrex"


def _build_client(uri: str) -> MongoClient[dict[str, Any]]:
    lower_uri = uri.lower()
    client_kwargs: dict[str, Any] = {
        "serverSelectionTimeoutMS": 10000,
    }
    if "connecttimeoutms=" not in lower_uri:
        client_kwargs["connectTimeoutMS"] = 10000
    if "sockettimeoutms=" not in lower_uri:
        client_kwargs["socketTimeoutMS"] = 30000
    if "retrywrites=" not in lower_uri:
        client_kwargs["retryWrites"] = True
    if lower_uri.startswith("mongodb+srv://") or "tls=true" in lower_uri or "ssl=true" in lower_uri:
        client_kwargs["tlsCAFile"] = certifi.where()
    return MongoClient(uri, **client_kwargs)


def ensure_indexes(db: Database[dict[str, Any]]) -> None:
    """Ensure all required MongoDB indexes exist (idempotent)."""
    db["users"].create_index([("id", ASCENDING)], unique=True, name="uq_users_id")
    db["users"].create_index([("email", ASCENDING)], unique=True, name="uq_users_email")
    db["users"].create_index([("username", ASCENDING)], unique=True, name="uq_users_username")
    # Backfill username_lower for existing user records so case-insensitive uniqueness is index-enforced
    for raw_u in db["users"].find(
        {"$or": [{"username_lower": {"$exists": False}}, {"username_lower": ""}]},
        {"_id": 1, "username": 1},
    ):
        uname = str(raw_u.get("username", "")).strip().lower()
        if uname:
            db["users"].update_one({"_id": raw_u["_id"]}, {"$set": {"username_lower": uname}})
    db["users"].create_index(
        [("username_lower", ASCENDING)],
        unique=True,
        partialFilterExpression={"username_lower": {"$type": "string", "$gt": ""}},
        name="uq_users_username_lower",
    )

    # Ensure last_xp_at is always populated on users so idx_users_xp_leaderboard serves sorts directly
    for raw_u in db["users"].find(
        {"$or": [{"last_xp_at": {"$exists": False}}, {"last_xp_at": None}]},
        {"_id": 1, "created_at": 1},
    ):
        fallback_dt = raw_u.get("created_at") or datetime.now(timezone.utc)
        db["users"].update_one({"_id": raw_u["_id"]}, {"$set": {"last_xp_at": fallback_dt}})

    db["users"].create_index(
        [("xp", DESCENDING), ("last_xp_at", ASCENDING), ("id", ASCENDING)],
        name="idx_users_xp_leaderboard",
    )

    db["modules"].create_index([("id", ASCENDING)], unique=True, name="uq_modules_id")
    db["modules"].create_index(
        [("order_index", ASCENDING)], unique=True, name="uq_modules_order_index"
    )
    db["modules"].create_index([("slug", ASCENDING)], unique=True, name="uq_modules_slug")
    db["modules"].create_index([("lessons.id", ASCENDING)], name="idx_modules_lessons_id")

    db["user_progress"].create_index(
        [("user_id", ASCENDING), ("lesson_id", ASCENDING)],
        unique=True,
        name="uq_user_progress_user_lesson",
    )
    db["user_progress"].create_index([("user_id", ASCENDING)], name="idx_user_progress_user_id")

    db["xp_transactions"].create_index([("id", ASCENDING)], unique=True, name="uq_xp_tx_id")
    db["xp_transactions"].create_index(
        [("idempotency_key", ASCENDING)],
        unique=True,
        partialFilterExpression={"idempotency_key": {"$type": "string", "$gt": ""}},
        name="uq_xp_tx_idempotency",
    )
    db["xp_transactions"].create_index([("user_id", ASCENDING)], name="idx_xp_tx_user_id")
    db["xp_transactions"].create_index([("created_at", ASCENDING)], name="idx_xp_tx_created_at")
    db["xp_transactions"].create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_xp_tx_user_created_desc",
    )
    db["xp_transactions"].create_index(
        [("user_id", ASCENDING), ("day_key", ASCENDING), ("source", ASCENDING)],
        name="idx_xp_tx_user_day_source",
    )
    db["xp_transactions"].create_index(
        [("counts_for_weekly", ASCENDING), ("created_at", DESCENDING), ("user_id", ASCENDING)],
        name="idx_xp_tx_weekly_created",
    )
    db["xp_transactions"].create_index(
        [("week_key", ASCENDING), ("counts_for_weekly", ASCENDING), ("user_id", ASCENDING)],
        name="idx_xp_tx_week_key_user",
    )

    db["idempotency_records"].create_index(
        [("user_id", ASCENDING), ("endpoint", ASCENDING), ("key", ASCENDING)],
        unique=True,
        name="uq_idempotency_user_endpoint_key",
    )
    db["idempotency_records"].create_index(
        [("created_at", ASCENDING)],
        expireAfterSeconds=7 * 24 * 3600,
        name="ttl_idempotency_records_7d",
    )

    # Phase 2: Real Daily Streaks & Daily Quests (no TTL on user_daily_quests — preserve full history)
    db["daily_activity_log"].create_index(
        [("user_id", ASCENDING), ("local_date", ASCENDING)],
        unique=True,
        name="uq_daily_activity_user_date",
    )
    db["daily_activity_log"].create_index(
        [("user_id", ASCENDING), ("local_date", DESCENDING)],
        name="idx_daily_activity_user_date_desc",
    )

    db["user_daily_quests"].create_index(
        [("quest_id", ASCENDING)],
        unique=True,
        name="uq_daily_quests_id",
    )
    db["user_daily_quests"].create_index(
        [("user_id", ASCENDING), ("local_date", ASCENDING), ("slot", ASCENDING)],
        unique=True,
        name="uq_daily_quests_user_date_slot",
    )
    db["user_daily_quests"].create_index(
        [("user_id", ASCENDING), ("local_date", DESCENDING)],
        name="idx_daily_quests_user_date",
    )
    db["user_daily_quests"].create_index(
        [("user_id", ASCENDING), ("status", ASCENDING), ("expires_at", ASCENDING)],
        name="idx_daily_quests_user_status_exp",
    )

    # Pre-create counters collection so atomic sequence operations never race collection catalog locks
    db["counters"].update_one({"_id": "__init__"}, {"$setOnInsert": {"seq": 0}}, upsert=True)

    db["assessments"].create_index([("id", ASCENDING)], unique=True, name="uq_assessments_id")
    db["assessments"].create_index([("user_id", ASCENDING)], name="idx_assessments_user_id")

    db["events"].create_index([("id", ASCENDING)], unique=True, name="uq_events_id")
    db["event_entries"].create_index(
        [("event_id", ASCENDING), ("user_id", ASCENDING)],
        unique=True,
        name="uq_event_entries_event_user",
    )

    db["user_achievements"].create_index(
        [("user_id", ASCENDING), ("achievement_id", ASCENDING)],
        unique=True,
        name="uq_user_achievements_user_ach",
    )

    db["community_posts"].create_index([("id", ASCENDING)], unique=True, name="uq_community_id")

    db["curriculum_documents"].create_index(
        [("id", ASCENDING)], unique=True, name="uq_curriculum_docs_id"
    )
    db["curriculum_documents"].create_index(
        [("is_active", ASCENDING)], name="idx_curriculum_docs_active"
    )

    db["quiz_sessions"].create_index([("id", ASCENDING)], unique=True, name="uq_quiz_sessions_id")
    db["quiz_sessions"].create_index(
        [("user_id", ASCENDING), ("started_at", ASCENDING)], name="idx_quiz_sessions_user"
    )
    db["quiz_sessions"].create_index(
        [("started_at", ASCENDING)],
        expireAfterSeconds=30 * 24 * 3600,
        name="ttl_quiz_sessions_30d",
    )

    db["question_history"].create_index(
        [("user_id", ASCENDING), ("scope", ASCENDING), ("seen_at", ASCENDING)],
        name="idx_qhistory_user_scope",
    )
    db["question_history"].create_index(
        [("user_id", ASCENDING), ("question_hash", ASCENDING)],
        name="idx_qhistory_user_hash",
    )
    db["question_history"].create_index(
        [("seen_at", ASCENDING)],
        expireAfterSeconds=30 * 24 * 3600,
        name="ttl_qhistory_30d",
    )


def _assert_replica_set_ready(client: MongoClient[dict[str, Any]]) -> None:
    """Verify MongoDB supports multi-document ACID transactions (Replica Set or mongos)."""
    hello = client.admin.command("hello")
    is_rs = bool(hello.get("setName"))
    is_mongos = hello.get("msg") == "isdbgrid"
    if not (is_rs or is_mongos):
        client.close()
        raise RuntimeError(
            "Pyrex requires a MongoDB replica set (Atlas or local `--replSet rs0`) for "
            "atomic XP ledger transactions, but the connected server is standalone. "
            "Run `backend/scripts/start_local_rs.ps1` and set "
            "`MONGODB_URI=mongodb://127.0.0.1:27018/?replicaSet=rs0` in `backend/.env`."
        )


def connect_db() -> Database[dict[str, Any]]:
    """Initialize the MongoDB client (thread-safe), verify replica-set support, and ensure indexes."""
    global _client, _database
    if _database is not None:
        return _database

    with _db_lock:
        if _database is not None:
            return _database

        uri = get_mongodb_uri()
        db_name = get_mongodb_db_name()

        client = _build_client(uri)
        try:
            client.admin.command("ping")
            _assert_replica_set_ready(client)
            db = client[db_name]
            ensure_indexes(db)
        except Exception:
            client.close()
            raise

        _client = client
        _database = db
        return db


def close_db() -> None:
    """Close the active MongoDB client and reset cached handles (thread-safe)."""
    global _client, _database
    with _db_lock:
        if _client is not None:
            _client.close()
        _client = None
        _database = None


def get_db() -> Database[dict[str, Any]]:
    """FastAPI dependency returning the active PyMongo Database instance."""
    db = _database
    if db is not None:
        return db
    return connect_db()


def get_next_sequence(db: Database[dict[str, Any]], name: str) -> int:
    """Atomically increment and return the next integer ID for a collection."""
    doc = db["counters"].find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(doc["seq"])
