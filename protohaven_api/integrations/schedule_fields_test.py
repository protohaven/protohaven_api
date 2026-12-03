# pylint: skip-file

import pytest

from protohaven_api.integrations import schedule_fields as sf


def test_schedule_field_linked(mocker):
    mocker.patch.object(sf, "linked_schedule_fields_enabled", return_value=True)
    assert sf.schedule_field("Short Description") == "Short Description (from Class)"
    assert sf.schedule_field("Name (from Area)") == "Name (from Area) (from Class)"


def test_schedule_field_unlinked(mocker):
    mocker.patch.object(sf, "linked_schedule_fields_enabled", return_value=False)
    assert sf.schedule_field("Short Description") == "Short Description"
    assert sf.schedule_field("Name (from Area)") == "Name (from Area)"


def test_schedule_event_id_field_default(mocker):
    mocker.patch.object(sf, "get_config", return_value="Neon ID")
    assert sf.schedule_event_id_field() == "Neon ID"
    assert sf.schedule_event_id_field_legacy() == "Event ID"


def test_schedule_event_id_field_switched(mocker):
    mocker.patch.object(sf, "get_config", return_value="Event ID")
    assert sf.schedule_event_id_field() == "Event ID"
    assert sf.schedule_event_id_field_legacy() == "Neon ID"


def test_schedule_event_id_field_rejects_invalid(mocker):
    mocker.patch.object(sf, "get_config", return_value="Bogus")
    with pytest.raises(RuntimeError, match="Invalid"):
        sf.schedule_event_id_field()
