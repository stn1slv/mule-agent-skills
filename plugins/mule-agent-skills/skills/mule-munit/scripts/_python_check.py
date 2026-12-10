"""Stop with a clear message on a Python older than 3.9, before code that needs 3.9 runs.

Every check script imports this module before its other modules. On Python 3.7
and 3.8 the scripts otherwise fail with "TypeError: 'type' object is not
subscriptable". Python 3.6 and older cannot even read the scripts, so they stop
with a SyntaxError before this check runs.
"""

import sys

MINIMUM = (3, 9)

if sys.version_info < MINIMUM:
    found = ".".join(str(part) for part in sys.version_info[:2])
    sys.stderr.write(
        f"This script needs Python {MINIMUM[0]}.{MINIMUM[1]} or later, but python3 is Python {found}. "
        "Run it with a newer Python, for example python3.12, or install one.\n"
    )
    sys.exit(3)
