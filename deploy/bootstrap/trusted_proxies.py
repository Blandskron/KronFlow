"""Print the network that KronIAM shares only with the gateway, whatever subnet Docker chose."""

import socket
import struct
from pathlib import Path


def network(address, routes):
    """The kernel writes these numbers in the byte order of the machine: little-endian in amd64 and arm64."""
    own = struct.unpack("<I", socket.inet_aton(address))[0]
    for line in routes.splitlines()[1:]:
        columns = line.split()
        start, mask = int(columns[1], 16), int(columns[7], 16)
        if mask and own & mask == start:
            return f"{socket.inet_ntoa(struct.pack('<I', start))}/{mask.bit_count()}"
    raise SystemExit("The network of the gateway was not found")


if __name__ == "__main__":
    print(network(socket.gethostbyname("kroniam-behind-gateway"), Path("/proc/net/route").read_text()))
