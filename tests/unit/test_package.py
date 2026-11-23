import receipt_kakeibo


def test_package_has_version() -> None:
    assert receipt_kakeibo.__version__ == "0.1.0"
