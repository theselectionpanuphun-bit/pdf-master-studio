import os
import tempfile

# Must run before any settings are read. Always overrides: xdist workers inherit the
# controller's environment but each needs its own database and storage.
os.environ["PMS_STORAGE_DIR"] = tempfile.mkdtemp(prefix="pms-test-")
os.environ.setdefault("PMS_FONT_CACHE", os.path.join(tempfile.gettempdir(), "pms-test-fonts.json"))
if os.environ.get("PMS_TEST_DATABASE_URL"):  # run the same suite on PostgreSQL
    os.environ["PMS_DATABASE_URL"] = os.environ["PMS_TEST_DATABASE_URL"]
