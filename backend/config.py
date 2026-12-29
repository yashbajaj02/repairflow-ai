import os
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://repairflow:repairflow@localhost:5432/repairflow")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "repairflow")
EXTRACTION_MODE = os.getenv("EXTRACTION_MODE", "mock")
