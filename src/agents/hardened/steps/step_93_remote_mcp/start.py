"""Entry point the Azure Functions host runs for the MCP server (custom handler).

A remote build on Flex Consumption installs dependencies into
``.python_packages/lib/site-packages``. The Functions host starts this process
itself (it is not the Python worker), so that folder is not on ``sys.path``
unless it is added here. Locally the folder does not exist and the virtual
environment is used, so this is a no-op.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
PACKAGES = os.path.join(ROOT, ".python_packages", "lib", "site-packages")

sys.path.insert(0, ROOT)
if os.path.isdir(PACKAGES):
    sys.path.insert(0, PACKAGES)

from agents.hardened.steps.step_93_remote_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()
