"""Create or upgrade the administrative schema named by PRODUCT_ADMIN_DATABASE_URL."""

from app.services.admin_migrations import migrate, product_engine

if __name__ == "__main__":
    engine = product_engine()
    try:
        print(f"product_admin v{migrate(engine)}")
    finally:
        engine.dispose()
