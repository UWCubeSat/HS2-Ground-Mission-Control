#run using: python3 verify_sdls.py gnd3_sdls_capture.pcap /path/tp/your/32bytekeyfile
# after your pcap file has been captured use this to view it: tcpdump -nn -X -r gnd3_sdls_capture.pcap

import contextlib
import itertools
import struct
import sys

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

pcap, keyfile = sys.argv[1], sys.argv[2]
with open(pcap, 'rb') as fh:
    d = fh.read()
e = '<' if d[:4] in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1') else '>'
off, frames = 24, []
while off + 16 <= len(d):
    incl = struct.unpack(e + 'I', d[off+8:off+12])[0]; off += 16
    p = d[off:off+incl][14:]; off += incl
    ihl = (p[0] & 15) * 4
    if p[9] == 17 and struct.unpack('>H', p[ihl+2:ihl+4])[0] == 50001:
        f = p[ihl+8:]
        if len(f) >= 40: frames.append(f)
print(len(frames), "frames found")

with open(keyfile, 'rb') as fh:
    raw = fh.read()
keys = []
if len(raw) == 32: keys.append(("raw 32 bytes", raw))
with contextlib.suppress(ValueError):
    if len(raw.strip()) == 64: keys.append(("hex text", bytes.fromhex(raw.strip().decode())))
if not keys: sys.exit("key file is not 32 raw bytes or 64 hex characters")

def aads(mh, spi, iv):
    return {"masked hdr": mh, "masked hdr+SPI": mh+spi, "masked hdr+SPI+IV": mh+spi+iv,
            "masked hdr+SPI+zero IV": mh+spi+bytes(12), "SPI+IV": spi+iv, "none": b""}

for f in frames:
    hdr, spi, iv = f[:5], f[5:7], f[7:19]
    body = f[19:-2]; ct, tag = body[:-16], body[-16:]
    for kname, key in keys:
        for m in itertools.product([0xFF,0x3F,0xCF,0x00],[0xFF,0x00],[0xFC,0xFF,0x00],[0x00,0xFF],[0xFF,0x00]):
            mh = bytes(h & x for h, x in zip(hdr, m))
            for aname, aad in aads(mh, spi, iv).items():
                try:
                    pt = AESGCM(key).decrypt(iv, ct + tag, aad or None)
                except InvalidTag:
                    continue
                print("TAG VERIFIED. key format:", kname, "| AAD:", aname, "| mask:", bytes(m).hex())
                print("plaintext packet:", pt.hex())
                bad = bytearray(ct + tag); bad[0] ^= 1
                try:
                    AESGCM(key).decrypt(iv, bytes(bad), aad or None)
                except InvalidTag:
                    print("control: flipping one bit makes the tag check FAIL, as it should")
                sys.exit(0)
print("No match: inconclusive (the AAD layout may differ), not proof of a problem")
