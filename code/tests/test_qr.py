"""The QR code is read back with a separate scanner (OpenCV) to prove a phone can read it."""
import pytest

from algotrade.auth import qr, totp

cv2 = pytest.importorskip("cv2")
numpy = pytest.importorskip("numpy")


def scan(rows, scale=8, border=4):
    cells = numpy.array([[0 if c == "1" else 255 for c in row] for row in rows], dtype=numpy.uint8)
    cells = numpy.pad(cells, border, constant_values=255)
    image = numpy.kron(cells, numpy.ones((scale, scale), dtype=numpy.uint8))
    return cv2.QRCodeDetector().detectAndDecode(image)[0]


@pytest.mark.parametrize("name", ["Shubh", "a_much.longer-login_name_123456"])
def test_scanner_reads_back_the_setup_address(name):
    secret = totp.new_secret()
    address = totp.uri(secret, name)
    rows = qr.matrix(address)
    assert len(rows) == len(rows[0]) and set("".join(rows)) <= {"0", "1"}
    assert scan(rows) == address
    assert secret in address
