import time

import requests


DEFAULT_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


class OverpassClient:
    def __init__(self, endpoints=DEFAULT_ENDPOINTS, retries=3, timeout=210, progress=None):
        self.endpoints = tuple(endpoints)
        self.retries = retries
        self.timeout = timeout
        self.progress = progress or (lambda message: None)

    def query(self, query_text):
        last_error = None
        for endpoint in self.endpoints:
            for attempt in range(1, self.retries + 1):
                self.progress(
                    f"Overpass: {endpoint} "
                    f"(Versuch {attempt}/{self.retries}, Timeout {self.timeout}s)"
                )
                started = time.monotonic()
                try:
                    response = requests.post(
                        endpoint,
                        data={"data": query_text},
                        timeout=self.timeout,
                        headers={"User-Agent": "osm-river-fahrplan/0.1"},
                    )
                    response.raise_for_status()
                    data = response.json()
                    if "elements" not in data:
                        raise RuntimeError("Overpass response has no elements field")
                    self.progress(
                        f"Overpass: Antwort nach {time.monotonic() - started:.1f}s, "
                        f"{len(data['elements'])} Elemente"
                    )
                    return data
                except (requests.RequestException, ValueError, RuntimeError) as exc:
                    last_error = exc
                    self.progress(
                        f"Overpass: fehlgeschlagen nach "
                        f"{time.monotonic() - started:.1f}s: {exc}"
                    )
                    if attempt < self.retries:
                        delay = min(12, 2**attempt)
                        self.progress(f"Overpass: neuer Versuch in {delay}s")
                        time.sleep(delay)
        raise RuntimeError(f"All Overpass endpoints failed. Last error: {last_error}")
