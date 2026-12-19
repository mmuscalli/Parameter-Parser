"""PyInstaller entry point for the Windows command line, rummaged-cli.exe (see parameter_extractor.spec)."""
import multiprocessing

# a reading worker started from the built app (reading_workers.py) runs the worker here, not the app
multiprocessing.freeze_support()

from parameter_extractor.cli import main

raise SystemExit(main())
