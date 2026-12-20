import pytest
from pydantic import ValidationError

from ape_vyper.config import Remapping


def test_remapping_preserves_equals_in_version_spec():
    r = Remapping.model_validate("dep_a=dependency_a@>=0.1.1")
    assert r.key == "dep_a"
    assert r.dependency_name == "dependency_a"
    assert r.dependency_version == ">=0.1.1"


def test_remapping_missing_equals_raises_validation_error():
    with pytest.raises(ValidationError):
        Remapping.model_validate("invalid_without_equals")
