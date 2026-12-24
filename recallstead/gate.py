"""The gate: the only way from a module to the internet.

The box has no network. For each connection a module asks for, the core
checks the address against the approved list, connects itself, and passes
the traffic through a local socket that is visible inside the box as
/gate/NUMBER. Encryption stays between the module and the other side.
"""

import ipaddress
import os
import shutil
import socket
import tempfile
import threading
from pathlib import Path

CONNECTIONS = 50  # in one run


class Refused(Exception):
    """(error code, plain sentence)"""


def _lookup(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Refused("unavailable", f"The address {host} was not found.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # A name outside could point to a machine at home. The owner did not agree to that.
        found = [entry for entry in found if ipaddress.ip_address(entry[4][0].partition("%")[0]).is_global]
        if not found:
            raise Refused("not-allowed", f"{host} points to a machine in your own network. To allow that, the module must list its number address.")
    return found


class Gate:
    def __init__(self, allowed, inside="/gate"):
        """`allowed` holds exact host:port text. `inside` is where the module sees the folder."""
        self.allowed = frozenset(allowed)
        self.folder = Path(tempfile.mkdtemp(prefix="recallstead-gate-"))  # private to this user; short enough for a socket
        self.inside = inside or str(self.folder)
        self._sockets = []
        self._count = 0
        self._closed = False

    def open(self, address):
        """Connect to a listed address. Returns the path the module must connect to."""
        if not isinstance(address, str) or address not in self.allowed:
            raise Refused("not-allowed", "This module may not connect to that address.")
        if self._count >= CONNECTIONS:
            raise Refused("too-big", f"This module already made {CONNECTIONS} connections in this run.")
        host, _, port = address.rpartition(":")
        for family, kind, protocol, _, place in _lookup(host, int(port)):
            far = socket.socket(family, kind, protocol)
            far.settimeout(10)
            try:
                far.connect(place)  # the number we checked, so the name cannot change in between
                break
            except OSError:
                far.close()
        else:
            raise Refused("unavailable", f"{address} did not answer.")
        far.settimeout(None)
        self._count += 1
        name = str(self._count)
        door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sockets += [far, door]
        door.bind(str(self.folder / name))
        door.listen(1)
        threading.Thread(target=self._serve, args=(door, far), daemon=True).start()
        return f"{self.inside}/{name}"

    def _serve(self, door, far):
        try:
            near, _ = door.accept()
        except OSError:
            return
        self._sockets.append(near)
        door.close()
        if self._closed:
            return near.close()
        back = threading.Thread(target=_pass_on, args=(far, near), daemon=True)
        back.start()
        _pass_on(near, far)
        back.join()
        near.close()
        far.close()

    def close(self):
        self._closed = True
        for each in list(self._sockets):
            try:
                each.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            each.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _pass_on(source, target):
    try:
        while data := source.recv(65536):
            target.sendall(data)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass
