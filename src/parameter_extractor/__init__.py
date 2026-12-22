__version__ = "0.7.74"  # the one place it is set: pyproject, the app bundle, About, run_summary.json

# The app's name (it was Parameter Extractor). Stored names stay as they were: the data folder
# (registry.APP_NAME), saved preferences, keychain entries, the Python package and the command-line tools.
APP_TITLE = "RUMMAGED"
APP_FULL_NAME = "Reconfigurable User-defined Modules for the Model-Assisted Gathering of Experimental Data"

# Every urllib request of the app trusts certifi's certificates as well as the system's (net.py: a fresh Windows
# installation lacks root certificates until a browser fetches them). Cheap: the context is built at first use.
from parameter_extractor import net as _net  # noqa: E402

_net.install()
