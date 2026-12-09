from .base import *  # noqa: F401,F403

DEBUG = True
if not SECRET_KEY:
    SECRET_KEY = "dev-insecure-key-do-not-use-in-production-0123456789abcdef"  # noqa: S105
MIDDLEWARE = [m for m in MIDDLEWARE if "whitenoise" not in m]  # noqa: F405