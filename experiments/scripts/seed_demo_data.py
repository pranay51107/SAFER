from __future__ import annotations

import argparse
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.database import ApiDatabase
from backend.api.native_auth import hash_password
from backend.api.settings import ApiSettings
from backend.persistence.config import PersistenceConfig
from backend.persistence.manager import PersistenceManager
from run_integrated import run_integrated_simulation


DEMO_ORGANIZATION = "demo-safer"

SCENARIOS = (
    ("normal-operation", "Normal Network Operation", 42, False),
    ("communication-disruption", "Communication Disruption", 1042, True),
    ("unreliable-agent", "Unreliable Agent Behavior", 2042, True),
    ("adversarial-evidence", "Adversarial Evidence", 3042, True),
    ("recovery-resilience", "Recovery and Resilience", 4042, True),
)


def _demo_password(role: str) -> tuple[str, str]:
    variable = {
        "ADMINISTRATOR": "SAFER_DEMO_ADMIN_PASSWORD",
        "OPERATIONS_CONTROLLER": "SAFER_DEMO_OPERATIONS_PASSWORD",
        "SECURITY_ANALYST": "SAFER_DEMO_ANALYST_PASSWORD",
        "RESEARCHER": "SAFER_DEMO_RESEARCHER_PASSWORD",
    }[role]
    password = os.getenv(variable)
    if password:
        return password, variable
    return "Demo-" + secrets.token_urlsafe(18) + "X9!", variable


def seed_demo_data(
    settings: ApiSettings,
    database: ApiDatabase,
    *,
    print_credentials: bool = False,
) -> dict:
    if not database.available:
        raise RuntimeError("Demo data requires a connected database")

    now = datetime.now(timezone.utc)
    users = database.database["safer_api_users"]
    runs = database.database["safer_api_runs"]
    audit = database.database["safer_api_audit"]
    created_users = 0
    updated_users = 0
    created_runs = 0
    updated_runs = 0

    accounts = (
        ("demo-admin", "Demo Administrator", "ADMINISTRATOR"),
        ("demo-operations", "Demo Operations Controller", "OPERATIONS_CONTROLLER"),
        ("demo-analyst", "Demo Security Analyst", "SECURITY_ANALYST"),
        ("demo-researcher", "Demo Researcher", "RESEARCHER"),
    )
    credentials: list[dict[str, str]] = []

    for user_id, name, role in accounts:
        password, variable = _demo_password(role)
        email = f"{user_id}@demo.safer"
        subject = f"safer:{user_id}"
        existing = users.find_one(
            {"demo_account": True, "email_normalized": email},
            {"_id": 0, "user_id": 1},
        )
        document = {
            "user_id": user_id,
            "native_subject": subject,
            "email": email,
            "email_normalized": email,
            "display_name": name,
            "password_hash": hash_password(password),
            "role": role,
            "organization_id": DEMO_ORGANIZATION,
            "status": "active",
            "demo_account": True,
            "updated_at": now,
        }
        if existing:
            users.update_one(
                {"user_id": user_id, "demo_account": True},
                {"$set": document},
            )
            updated_users += 1
        else:
            document["created_at"] = now
            users.insert_one(document)
            created_users += 1
        if print_credentials:
            credentials.append({
                "account": name,
                "email": email,
                "password_environment_variable": variable,
                "password": password if os.getenv(variable) else "<generated-for-this-run>",
            })

    runs.delete_many({
        "organization_id": DEMO_ORGANIZATION,
        "demo_data": True,
    })

    for scenario_id, name, seed, jamming in SCENARIOS:
        result = run_integrated_simulation(
            ticks=6,
            jammed=jamming,
            seed=seed,
            persistence=PersistenceManager(PersistenceConfig(enabled=False)),
            write_output=False,
            verbose=False,
        )
        owners = (
            ("safer:demo-operations", "simulation", "operations"),
            ("safer:demo-analyst", "simulation", "analyst"),
            ("safer:demo-researcher", "experiment", "researcher"),
        )
        for owner_id, run_type, role_label in owners:
            run_id = f"demo-{role_label}-{scenario_id}"
            run_document = {
                "run_id": run_id,
                "run_type": run_type,
                "owner_id": owner_id,
                "organization_id": DEMO_ORGANIZATION,
                "configuration": {
                    "ticks": 6,
                    "seed": seed,
                    "jamming_enabled": jamming,
                },
                "idempotency_key": f"demo-seed-{role_label}-{scenario_id}",
                "status": "completed",
                "demo_data": True,
                "scenario_id": scenario_id,
                "scenario_name": name,
                "synthetic": True,
                "result": result,
                "created_at": now,
                "updated_at": now,
                "completed_at": now,
                "failure_code": None,
            }
            existing = runs.find_one(
                {"run_id": run_id, "organization_id": DEMO_ORGANIZATION, "demo_data": True},
                {"_id": 1},
            )
            if existing:
                runs.replace_one(
                    {"run_id": run_id, "organization_id": DEMO_ORGANIZATION, "demo_data": True},
                    run_document,
                )
                updated_runs += 1
            else:
                runs.insert_one(run_document)
                created_runs += 1

    audit.insert_one({
        "organization_id": DEMO_ORGANIZATION,
        "actor_id": "safer:demo-admin",
        "action": "demo.seed",
        "target_id": DEMO_ORGANIZATION,
        "outcome": "success",
        "created_at": now,
    })

    return {
        "organization_id": DEMO_ORGANIZATION,
        "created_users": created_users,
        "updated_users": updated_users,
        "created_runs": created_runs,
        "updated_runs": updated_runs,
        "scenario_count": len(SCENARIOS),
        "credentials": credentials if print_credentials else [],
    }


def reset_demo_data(database: ApiDatabase) -> dict:
    if not database.available:
        raise RuntimeError("Demo reset requires a connected database")
    runs = database.database["safer_api_runs"]
    users = database.database["safer_api_users"]
    audit = database.database["safer_api_audit"]
    deleted_runs = runs.delete_many({
        "organization_id": DEMO_ORGANIZATION,
        "demo_data": True,
    }).deleted_count
    deleted_users = users.delete_many({
        "organization_id": DEMO_ORGANIZATION,
        "demo_account": True,
    }).deleted_count
    audit.insert_one({
        "organization_id": DEMO_ORGANIZATION,
        "actor_id": "safer:demo-admin",
        "action": "demo.reset",
        "target_id": DEMO_ORGANIZATION,
        "outcome": "success",
        "created_at": datetime.now(timezone.utc),
    })
    return {
        "deleted_runs": deleted_runs,
        "deleted_users": deleted_users,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed deterministic SAFER demonstration data")
    parser.add_argument("--reset", action="store_true", help="Remove only demo organization records")
    parser.add_argument("--print-demo-credentials", action="store_true", help="Print explicitly configured demo credentials locally")
    args = parser.parse_args()

    settings = ApiSettings.from_environment()
    database = ApiDatabase(settings)
    if not database.connect():
        raise SystemExit("MongoDB Atlas is unavailable")
    try:
        if args.reset:
            print(reset_demo_data(database))
        else:
            print(seed_demo_data(
                settings,
                database,
                print_credentials=args.print_demo_credentials,
            ))
    finally:
        database.close()


if __name__ == "__main__":
    main()
