# Double-click this file to show the QR code for your phone.
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)
sys.argv = [os.path.join(HERE, "deck.py"), "--qr"]
import deck  # noqa: E402

deck.main()
