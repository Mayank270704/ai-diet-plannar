#!/usr/bin/env python
"""Compatibility shim for the original prototype entry point.

The prototype's single-file stdlib server has been replaced by the Flask app in
`backend/`. The old `POST /diet-plan` contract still works (see
`backend/app.py`), so this file just starts the real server.

Prefer `python run.py`.
"""

if __name__ == "__main__":
    print("mock_backend.py is deprecated - starting the real app instead.\n"
          "Use `python run.py` from now on.\n")
    from run import main
    raise SystemExit(main())
