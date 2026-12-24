"""Tests for Google Form submission"""

from protohaven_api.integrations import forms


def test_form_response_url():
    """Viewform and bare form URLs both resolve to the formResponse endpoint"""
    base = "https://docs.google.com/forms/d/e/abc"
    assert forms.form_response_url(base + "/viewform") == base + "/formResponse"
    assert forms.form_response_url(base + "/viewform/") == base + "/formResponse"
    assert forms.form_response_url(base + "/") == base + "/formResponse"
    assert forms.form_response_url(base) == base + "/formResponse"


def test_submit_google_form(mocker):
    """Only configured keys are submitted, mapped to their entry IDs"""
    mocker.patch.object(
        forms,
        "get_config",
        return_value={
            "test": {
                "base_url": "https://docs.google.com/forms/d/e/abc/viewform",
                "keys": {
                    "email": "emailAddress",
                    "name": "entry.1",
                    "tools": "entry.2",
                },
            }
        },
    )
    submit = mocker.patch.object(forms, "get_connector")
    forms.submit_google_form(
        "test",
        {"email": "a@b.com", "name": "Jane", "tools": ["T1", "T2"], "ignored": "x"},
        extra_params={"pageHistory": "0,1"},
    )
    args, kwargs = submit.return_value.google_form_submit.call_args
    assert args[0] == "https://docs.google.com/forms/d/e/abc/formResponse"
    assert kwargs["params"] == {
        "emailAddress": "a@b.com",
        "entry.1": "Jane",
        "entry.2": ["T1", "T2"],
        "submit": "Submit",
        "usp": "pp_url",
        "pageHistory": "0,1",
    }


def test_submit_google_form_skips_none(mocker):
    """Unset (None) values are omitted so Google doesn't record 'None'"""
    mocker.patch.object(
        forms,
        "get_config",
        return_value={
            "test": {
                "base_url": "https://docs.google.com/forms/d/e/abc/",
                "keys": {"email": "emailAddress"},
            }
        },
    )
    submit = mocker.patch.object(forms, "get_connector")
    forms.submit_google_form("test", {"email": None})
    _, kwargs = submit.return_value.google_form_submit.call_args
    assert "emailAddress" not in kwargs["params"]
