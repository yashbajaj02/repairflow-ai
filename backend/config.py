import os
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://repairflow:repairflow@localhost:5432/repairflow")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "repairflow")
EXTRACTION_MODE = os.getenv("EXTRACTION_MODE", "mock")
CLOUD_MODE = bool(os.getenv("VERCEL")) or os.getenv("REPAIRFLOW_CLOUD", "").lower() == "true"
DEMO_ACCESS_TOKEN = os.getenv("DEMO_ACCESS_TOKEN", "")
MODEL_DAILY_LIMIT = int(os.getenv("MODEL_DAILY_LIMIT", "0"))
CLOUD_DATABASES_CONFIGURED = bool(os.getenv("DATABASE_URL") and os.getenv("MONGO_URL"))
POSTGRES_CONFIGURED = bool(os.getenv("DATABASE_URL"))
MONGO_CONFIGURED = bool(os.getenv("MONGO_URL"))
PUBLIC_DEMO_ENABLED = os.getenv("PUBLIC_DEMO_ENABLED", "false").lower() == "true"
CRON_SECRET = os.getenv("CRON_SECRET", "")
