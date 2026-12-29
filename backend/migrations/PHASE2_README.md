# Phase 2A — Real Daily Streaks & Daily Quests Migration Runbook

This runbook documents the additive schema upgrade, verifiable activity backfill, index creation, and rollback procedure for **Phase 2A** on top of the Phase 1 authoritative XP ledger (`fba2a1c`).

---

## 1. Dependency Addition

- Added `tzdata>=2024.2` to `backend/requirements.txt` so Python's stdlib `zoneinfo.ZoneInfo` resolves all IANA timezones reliably on Windows, macOS, and Linux containers without external services.

---

## 2. Additive Schema & Index Changes

| Collection | Changes | Retention / Compatibility |
|---|---|---|
| `users` | Adds `longest_streak`, `last_qualifying_date`, `timezone`, `timezone_updated_at`, `timezone_manually_set`, `streak_freezes`, `max_streak_freezes`, `auto_freeze_enabled`, `last_freeze_used_date`, `last_freeze_refill_streak`. | **Additive only.** Existing `xp`, `streak`, cosmetics, and progression remain untouched. `longest_streak` preserves existing historical `streak` values. |
| `daily_activity_log` | New collection tracking verified daily qualifying learning activities and freeze-protected dates. Unique index `uq_daily_activity_user_date` (`(user_id, local_date)`) + `idx_daily_activity_user_date_desc`. | Preserved permanently (no TTL). |
| `user_daily_quests` | New collection storing per-user daily quest assignments (`timezone`, `local_date`, `slot`, `progress`, `counted_refs`, automatic `xp_awarded`, `xp_transaction_id`). Unique indexes `uq_daily_quests_id` and `uq_daily_quests_user_date_slot` + query indexes `idx_daily_quests_user_date` and `idx_daily_quests_user_status_exp`. | **No TTL index** — full quest assignment, completion, and reward history is preserved. |
| `game_data.py` | Adds 5 additive achievements (`streak_3`, `streak_7`, `streak_30`, `daily_quest_first`, `daily_sweep`). | No existing XP values or evolution thresholds changed. |

---

## 3. Verifiable Activity Backfill Policy

`last_qualifying_date` is **never** derived from `users.last_xp_at` or arbitrary `xp_transactions` (such as signup welcome XP or migration reconciliation entries). It is populated **only** when independently verifiable qualifying activity records exist in:
1. `user_progress` (`completed == True`)
2. `quiz_sessions` (`session_type == "module_quiz"`, `lesson_id == None`, `passed == True`, `total_questions >= 3`, `submitted_at != None`)
3. `assessments` (`passed == True`, `score >= 1`, `submitted_at != None`)
4. `event_entries` (`submitted_at != None`, `correct_count / total_questions >= 0.5`)

Accounts with no verifiable qualifying activity receive `last_qualifying_date = None`.

---

## 4. Migration & Rollback Commands

Run from `backend/`:

```bash
# 1. Inspect planned changes (read-only)
python migrations/migrate_phase2_streaks_quests.py --dry-run

# 2. Apply idempotent migration (auto-creates JSON backup in migrations/backups/)
python migrations/migrate_phase2_streaks_quests.py --apply

# 3. Verify Phase 2A schema, indexes (0 TTL on quests), and Phase 1 XP ledger integrity
python migrations/migrate_phase2_streaks_quests.py --verify

# 4. Roll back users, daily_activity_log, and user_daily_quests if needed
python migrations/migrate_phase2_streaks_quests.py --rollback migrations/backups/pre_phase2_<timestamp>.json --drop-indexes
```
