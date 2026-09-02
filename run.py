#!/usr/bin/env python
"""Start the AI Diet Planner.

    python run.py              # http://127.0.0.1:8000
    PORT=5000 python run.py    # different port
    DEBUG=true python run.py   # auto-reload

Serves both the API and the frontend, so there is nothing else to start.
"""

import sys

from backend.ai_service import status as ai_status
from backend.app import app
from backend.config import settings


def main() -> int:
    ai = ai_status()
    print("=" * 62)
    print("  AI Diet Planner")
    print("  App        http://%s:%d" % (settings.host, settings.port))
    print("  API        http://%s:%d/api/health" % (settings.host, settings.port))
    print("  AI mode    %s - %s" % (ai["mode"].upper(), ai["detail"]))
    if settings.debug:
        print("  DEBUG      on (do not use in production)")
    print("=" * 62)
    app.run(host=settings.host, port=settings.port, debug=settings.debug,
            threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
