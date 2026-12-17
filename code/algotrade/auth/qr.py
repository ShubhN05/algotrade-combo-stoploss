"""Turns the phone-code setup address into a QR code, on this computer.

The address holds the secret key, so it is never sent to an online QR service.
"""
from reportlab.graphics.barcode import qrencoder


def matrix(text: str) -> list:
    """Rows of "1" (dark) and "0" (light), without the white border."""
    code = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    code.addData(text)
    code.make()
    size = code.getModuleCount()
    return ["".join("1" if code.isDark(row, column) else "0" for column in range(size))
            for row in range(size)]
