# Small, dependency-free certificate maker for Phone Deck's HTTPS port.
#
# iPhones only give web pages access to the motion sensors over HTTPS, so the Air mouse needs it.
# This makes:
#   ca.crt / ca.key         - your own "Phone Deck" certificate authority (made once, kept)
#   server.crt / server.key - the deck's certificate, signed by that CA, for this computer's addresses
#                             (made again automatically when the addresses change)
# Install ca.crt on the iPhone once (the deck page links to it) and the Air mouse page opens without warnings.
# Pure Python: ECDSA P-256 + SHA-256, hand-written DER. Only the standard library is used.
import datetime
import hashlib
import ipaddress
import os
import secrets

# ---------------------------------------------------------------- P-256 maths ---
P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
A = P - 3
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
GX = 0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296
GY = 0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5


def _dbl(p):
    x, y, z = p
    if not y:
        return (0, 1, 0)
    yy = y * y % P
    s = 4 * x * yy % P
    zz = z * z % P
    m = 3 * (x - zz) * (x + zz) % P
    x3 = (m * m - 2 * s) % P
    return (x3, (m * (s - x3) - 8 * yy * yy) % P, 2 * y * z % P)


def _add(p, q):
    if not p[2]:
        return q
    if not q[2]:
        return p
    x1, y1, z1 = p
    x2, y2, z2 = q
    z1z1, z2z2 = z1 * z1 % P, z2 * z2 % P
    u1, u2 = x1 * z2z2 % P, x2 * z1z1 % P
    s1, s2 = y1 * z2 * z2z2 % P, y2 * z1 * z1z1 % P
    if u1 == u2:
        return _dbl(p) if s1 == s2 else (0, 1, 0)
    h, r = (u2 - u1) % P, (s2 - s1) % P
    hh = h * h % P
    hhh = h * hh % P
    v = u1 * hh % P
    x3 = (r * r - hhh - 2 * v) % P
    return (x3, (r * (v - x3) - s1 * hhh) % P, h * z1 * z2 % P)


def _mul(k, x=GX, y=GY):
    result, addend = (0, 1, 0), (x, y, 1)
    while k:
        if k & 1:
            result = _add(result, addend)
        addend = _dbl(addend)
        k >>= 1
    x, y, z = result
    zi = pow(z, P - 2, P)
    return (x * zi * zi % P, y * zi * zi * zi % P)


def new_key():
    d = secrets.randbelow(N - 1) + 1
    return d, _mul(d)


def sign(d, data):
    z = int.from_bytes(hashlib.sha256(data).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = _mul(k)[0] % N
        s = pow(k, N - 2, N) * (z + r * d) % N
        if r and s:
            return r, s


# ------------------------------------------------------------------------ DER ---
def _len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def tlv(tag, content):
    return bytes([tag]) + _len(len(content)) + content


def seq(*items):
    return tlv(0x30, b"".join(items))


def integer(n):
    b = n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big")  # leading 0 keeps it positive
    return tlv(0x02, b)


def oid(dotted):
    parts = [int(p) for p in dotted.split(".")]
    out = bytes([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(chunk))
    return tlv(0x06, out)


def bitstring(b, unused=0):
    return tlv(0x03, bytes([unused]) + b)


def octets(b):
    return tlv(0x04, b)


def utf8(s):
    return tlv(0x0C, s.encode("utf-8"))


def gentime(t):
    if t.year < 2050:
        return tlv(0x17, t.strftime("%y%m%d%H%M%SZ").encode())
    return tlv(0x18, t.strftime("%Y%m%d%H%M%SZ").encode())


def ctx(n, content, constructed=True):
    return tlv((0xA0 if constructed else 0x80) | n, content)


OID_EC = "1.2.840.10045.2.1"
OID_P256 = "1.2.840.10045.3.1.7"
OID_ECDSA_SHA256 = "1.2.840.10045.4.3.2"


def name(cn):
    return seq(tlv(0x31, seq(oid("2.5.4.10"), utf8("Phone Deck"))),
               tlv(0x31, seq(oid("2.5.4.3"), utf8(cn))))


def pub_bytes(pub):
    return b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")


def spki(pub):
    return seq(seq(oid(OID_EC), oid(OID_P256)), bitstring(pub_bytes(pub)))


def ext(o, value, critical=False):
    return seq(oid(o), tlv(0x01, b"\xff") if critical else b"", octets(value))


def make_cert(subject_cn, pub, issuer_cn, issuer_key, issuer_pub, days, ca=False, ips=(), dns=()):
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    ski = hashlib.sha1(pub_bytes(pub)).digest()
    aki = hashlib.sha1(pub_bytes(issuer_pub)).digest()
    exts = [ext("2.5.29.19", seq(tlv(0x01, b"\xff"), integer(0)) if ca else seq(), critical=True),
            # keyUsage: CA = digitalSignature + keyCertSign + cRLSign, server = digitalSignature
            ext("2.5.29.15", bitstring(b"\x86", 1) if ca else bitstring(b"\x80", 7), critical=True),
            ext("2.5.29.14", octets(ski)),
            ext("2.5.29.35", seq(ctx(0, aki, constructed=False)))]
    if not ca:
        exts.append(ext("2.5.29.37", seq(oid("1.3.6.1.5.5.7.3.1"))))  # serverAuth
        alt = b"".join(ctx(2, d.encode(), constructed=False) for d in dns)
        alt += b"".join(ctx(7, ipaddress.ip_address(i).packed, constructed=False) for i in ips)
        exts.append(ext("2.5.29.17", seq(alt)))
    tbs = seq(ctx(0, integer(2)),
              integer(secrets.randbits(120) | (1 << 120)),
              seq(oid(OID_ECDSA_SHA256)),
              name(issuer_cn),
              seq(gentime(now - datetime.timedelta(days=1)), gentime(now + datetime.timedelta(days=days))),
              name(subject_cn),
              spki(pub),
              ctx(3, seq(*exts)))
    r, s = sign(issuer_key, tbs)
    return seq(tbs, seq(oid(OID_ECDSA_SHA256)), bitstring(seq(integer(r), integer(s))))


def key_der(d, pub):
    return seq(integer(1), octets(d.to_bytes(32, "big")), ctx(0, oid(OID_P256)), ctx(1, bitstring(pub_bytes(pub))))


def pem(kind, der):
    import base64
    b = base64.b64encode(der).decode()
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (kind, "\n".join(b[i:i + 64] for i in range(0, len(b), 64)), kind)


def unpem(text):
    import base64
    body = "".join(line for line in text.splitlines() if line and not line.startswith("-----"))
    return base64.b64decode(body)


def _read_key(path):
    der = unpem(open(path).read())
    # SEC1: 30 .. 02 01 01 04 20 <32 bytes d> ...
    i = der.find(b"\x04\x20")
    d = int.from_bytes(der[i + 2:i + 34], "big")
    return d, _mul(d)


# --------------------------------------------------------------------- public ---
def ensure(folder, ips, dns=()):
    """Makes sure folder has a CA and a server certificate covering `ips` and `dns`.
    Returns (server_chain_path, server_key_path, ca_cert_path)."""
    os.makedirs(folder, exist_ok=True)
    ca_crt, ca_key = os.path.join(folder, "ca.crt"), os.path.join(folder, "ca.key")
    srv_crt, srv_key = os.path.join(folder, "server.crt"), os.path.join(folder, "server.key")
    stamp = os.path.join(folder, "server.names")
    if not (os.path.exists(ca_crt) and os.path.exists(ca_key)):
        d, pub = new_key()
        cert = make_cert("Phone Deck CA", pub, "Phone Deck CA", d, pub, 3650, ca=True)
        _write(ca_key, pem("EC PRIVATE KEY", key_der(d, pub)), private=True)
        _write(ca_crt, pem("CERTIFICATE", cert))
        for p in (srv_crt, srv_key, stamp):
            if os.path.exists(p):
                os.remove(p)
    want = "\n".join(sorted(set(ips)) + sorted(set(dns)))
    have = open(stamp).read() if os.path.exists(stamp) else None
    if have != want or not (os.path.exists(srv_crt) and os.path.exists(srv_key)):
        ca_d, ca_pub = _read_key(ca_key)
        d, pub = new_key()
        cert = make_cert("Phone Deck", pub, "Phone Deck CA", ca_d, ca_pub, 800, ips=sorted(set(ips)), dns=sorted(set(dns)))
        _write(srv_key, pem("EC PRIVATE KEY", key_der(d, pub)), private=True)
        _write(srv_crt, pem("CERTIFICATE", cert) + open(ca_crt).read())
        _write(stamp, want)
    return srv_crt, srv_key, ca_crt


def _write(path, text, private=False):
    with open(path, "w") as f:
        f.write(text)
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def ca_der(ca_cert_path):
    return unpem(open(ca_cert_path).read().split("-----END CERTIFICATE-----")[0])
