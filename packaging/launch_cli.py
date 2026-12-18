"""PyInstaller entry point for the Windows command line, rummaged-cli.exe (see parameter_extractor.spec)."""
from parameter_extractor.cli import main

raise SystemExit(main())
