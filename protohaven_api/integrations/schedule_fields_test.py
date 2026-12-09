# pylint: skip-file

from protohaven_api.integrations import schedule_fields as sf


def test_schedule_field_linked(mocker):
    mocker.patch.object(sf, "linked_schedule_fields_enabled", return_value=True)
    assert sf.schedule_field("Short Description") == "Short Description (from Class)"
    assert sf.schedule_field("Name (from Area)") == "Name (from Area) (from Class)"


def test_schedule_field_unlinked(mocker):
    mocker.patch.object(sf, "linked_schedule_fields_enabled", return_value=False)
    assert sf.schedule_field("Short Description") == "Short Description"
    assert sf.schedule_field("Name (from Area)") == "Name (from Area)"
