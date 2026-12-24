"""Form submission methods"""

from protohaven_api.config import get_config
from protohaven_api.integrations.data.connector import get as get_connector


def form_response_url(base_url: str) -> str:
    """Return the submission endpoint for a Google Form.

    Config `base_url` values point at the human-facing `/viewform` page (they're
    also used to build prefill links), but submissions must be sent to the
    sibling `/formResponse` endpoint.
    """
    base = base_url.rstrip("/")
    if base.endswith("/viewform"):
        base = base[: -len("/viewform")]
    return base + "/formResponse"


def submit_google_form(form_name, data, extra_params=None):
    """Submit a google form; see config.yaml for form names

    Values may be lists (e.g. checkbox answers), which are submitted as repeated
    `entry.*` parameters as Google Forms expects.
    """

    cfg = get_config("forms")[form_name]
    params = {}
    for k, v in data.items():
        if k in cfg["keys"] and v is not None:
            params[cfg["keys"][k]] = v
    # Included by default on all google forms
    params["submit"] = "Submit"
    params["usp"] = "pp_url"
    params.update(extra_params or {})
    return get_connector().google_form_submit(
        form_response_url(cfg["base_url"]), params=params
    )
