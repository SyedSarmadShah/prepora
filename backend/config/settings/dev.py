from .base import *  # noqa: F401,F403

DEBUG = True
if not SECRET_KEY:
    SECRET_KEY = "dev-insecure-key-do-not-use-in-production"  # noqa: S105
