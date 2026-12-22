"""Allow ``python -m oidc_service`` execution."""

import os

from oidc_service.main import app, ssl_context

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5002")),
        ssl_context=ssl_context,
    )
