"""Den-native minor actors — apprentices.

The multi-actor substrate the directive describes: lightweight embodied
sims sharing SoftBody physics and steering primitives with a reduced
mind — never a second companion, never a full Brain. The companion's
one-authoritative-creature invariant is untouched: apprentices live in
the Den ecosystem and nowhere else.
"""

from .actor import Apprentice          # noqa: F401
from .mind import ApprenticeMind       # noqa: F401
from .registry import APPRENTICES, apprentice  # noqa: F401
