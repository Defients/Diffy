"""Chat bot action. Supply a fixed argument per command, or pipe lines via stdin."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diffy.events.relay import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
