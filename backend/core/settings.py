import os


def is_production() -> bool:
    """True on Vercel production deployments, or when APP_ENV=production is set elsewhere."""
    return os.getenv("VERCEL_ENV") == "production" or os.getenv("APP_ENV") == "production"
