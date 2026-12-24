"""Deployment step, run once before the API starts:  python -m apps.api.manage

Upgrades the database and creates the first administrator from PMS_ADMIN_EMAIL / PMS_ADMIN_PASSWORD.
"""
from database.session import migrate, new_session
from doc_service import storage

from . import auth


def main() -> None:
    storage.ensure_dirs()
    migrate()
    with new_session() as db:
        auth.bootstrap(db)
    print("database ready")


if __name__ == "__main__":
    main()
