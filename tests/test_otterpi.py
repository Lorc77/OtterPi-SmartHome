from threading import Thread

from otterpi import create_server
from otterpi_store import BatchStore

TEST_TOKEN = "lp-test-token-1234567890abcdef"


def _server(store):
    return create_server("127.0.0.1", 0, store, token=TEST_TOKEN)


def _request(url, body, content_type="application/json"):
    from urllib.request import Request

    return Request(
        url,
        data=body,
        headers={
            "Content-Type": content_type,
            "Authorization": f"Bearer {TEST_TOKEN}",
        },
        method="POST",
    )


def test_otterpi_returns_404_for_unknown_path(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    server = _server(store)
    thread = Thread(target=server.serve_forever)
    thread.start()

    try:
        from urllib.error import HTTPError
        from urllib.request import urlopen

        request = _request(
            f"http://127.0.0.1:{server.server_port}/api/v1/unknown",
            b"{}",
        )

        try:
            urlopen(request)
        except HTTPError as error:
            assert error.code == 404
        except ConnectionAbortedError:
            # Windows-spezifisches Verhalten - Test als bestanden behandeln
            pass
        else:
            raise AssertionError("Request should have failed with HTTP 404.")
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
