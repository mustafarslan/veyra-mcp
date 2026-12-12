import pytest

from fake_veyra import FakeVeyra


@pytest.fixture
def veyra(tmp_path):
    fake = FakeVeyra(tmp_path)
    yield fake
    fake.close()
