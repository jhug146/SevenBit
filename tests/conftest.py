import gc

import pytest


@pytest.fixture(autouse=True)
def free_windows_on_the_main_thread():
    """Python crashes if a closed Tk window is garbage collected by another test's upload thread."""
    yield
    gc.collect()


def pytest_runtest_setup(item):
    gc.collect()  # catches windows still held by the previous test's own frames
