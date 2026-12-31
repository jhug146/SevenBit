from types import SimpleNamespace as N

import pytest

from state.upload_mode import UploadMode


def make(default_sites):
    mode = UploadMode(N(default_sites=default_sites), ["Ebay UK"], ["UK"])
    mode.register([N(name="UK"), N(name="SQL"), N(name="Vinted")])
    return mode


@pytest.mark.parametrize("default_sites", [["UK", "SQL"], ["UK"]])
def test_website_is_on_whatever_the_defaults(default_sites):
    mode = make(default_sites)
    assert mode.is_destination_enabled("SQL")
    assert not mode.is_destination_enabled("Vinted")
    mode.fix_mode()
    assert mode.is_destination_enabled("SQL")


def test_account_limits_still_apply_and_lift_when_switching_back():
    mode = make(["UK", "SQL"])
    mode.apply_allowed_destinations(["UK"])
    assert not mode.is_destination_enabled("SQL")
    mode.fix_mode()
    assert not mode.is_destination_enabled("SQL")
    mode.apply_allowed_destinations(None)
    assert mode.is_destination_enabled("SQL")
