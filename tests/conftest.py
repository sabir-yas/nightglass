import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(request, monkeypatch):
    """Only integration tests may open a connection."""
    if request.node.get_closest_marker("integration"):
        return

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("network is disabled in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
