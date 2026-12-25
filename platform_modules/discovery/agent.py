"""Compatibility entry point for existing scheduled jobs."""
from platform_modules.connections.agent import main

if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Agent failed. Check local configuration and permissions.") from None
