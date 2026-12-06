# Run this ONCE on your PC (not on the Pico):   py pc-tools/make_cert.py
# It makes the HTTPS certificate the Pico needs for the Air mouse:
#   ../certs/      -> copy this folder onto the CIRCUITPY drive (server.crt, server.key, ca.der)
#   ca/            -> stays on your PC (your private "Phone Deck CA"); don't copy it to the Pico or GitHub
# Then on the iPhone: deck -> Tools -> Air mouse -> Install certificate.
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devcert  # noqa: E402

work = os.path.join(HERE, "ca")
chain, key, ca = devcert.ensure(work, ["192.168.4.1"], [])
out = os.path.join(os.path.dirname(HERE), "certs")
os.makedirs(out, exist_ok=True)
shutil.copy(chain, os.path.join(out, "server.crt"))
shutil.copy(key, os.path.join(out, "server.key"))
with open(os.path.join(out, "ca.der"), "wb") as f:
    f.write(devcert.ca_der(ca))
print("Made", out)
print("Copy the certs folder and air.html onto the Pico (CIRCUITPY drive). Don't copy pc-tools.")
