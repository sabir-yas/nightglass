import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(request, monkeypatch):
    """Only integration tests may open a connection."""
    if request.node.get_closest_marker("integration"):
        return
    connect, socketpair = socket.socket.connect, socket.socketpair

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("network is disabled in tests")

    def local_pair(*args, **kwargs):
        # On Windows an event loop wakes itself through a pair of loopback sockets.
        with monkeypatch.context() as allowed:
            allowed.setattr(socket.socket, "connect", connect)
            return socketpair(*args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "socketpair", local_pair)
