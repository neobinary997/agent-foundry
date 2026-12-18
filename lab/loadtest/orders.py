import time
from urllib.error import HTTPError
from urllib.request import urlopen


def request() -> tuple[int, float]:
    start = time.monotonic()
    try:
        with urlopen("http://127.0.0.1:18080/orders/1", timeout=4) as response:
            response.read()
            status = response.status
    except HTTPError as error:
        status = error.code
    return status, round((time.monotonic() - start) * 1000, 2)
