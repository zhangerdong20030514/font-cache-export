"""Bootstrap only the application's own modules in the isolated Python runtime."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_cache_gui import main

main()
