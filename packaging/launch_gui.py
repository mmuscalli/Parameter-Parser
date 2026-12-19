"""PyInstaller entry point for the desktop app (see parameter_extractor.spec)."""
import multiprocessing

# a reading worker started from the built app (reading_workers.py) runs the worker here, not the app
multiprocessing.freeze_support()

from parameter_extractor.gui.app import main

raise SystemExit(main())
