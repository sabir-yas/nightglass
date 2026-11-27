"""A small FHIR REST client. Every failure raises FhirError; nothing is skipped quietly."""

from urllib.parse import urlencode

import httpx

HEADERS = {"Accept": "application/fhir+json", "Content-Type": "application/fhir+json"}


class FhirError(RuntimeError):
    pass


class FhirClient:
    def __init__(
        self, base_url: str, transport: httpx.BaseTransport | None = None, timeout: float = 30
    ):
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(transport=transport, timeout=timeout, headers=HEADERS)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._http.close()

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            response = self._http.request(method, url, **kwargs)
        except httpx.HTTPError as error:
            raise FhirError(f"cannot reach FHIR server at {self.base_url}: {error}") from error
        if not response.is_success:
            raise FhirError(
                f"{method} {url} returned {response.status_code}: {response.text[:500]}"
            )
        return response

    def create_if_absent(self, resource: dict, system: str, value: str) -> tuple[str, bool]:
        """Conditional create. Returns ("Type/id", True if this call created it)."""
        resource_type = resource["resourceType"]
        response = self._send(
            "POST",
            f"{self.base_url}/{resource_type}",
            json=resource,
            headers={
                "If-None-Exist": urlencode({"identifier": f"{system}|{value}"}),
                "Prefer": "return=representation",
            },
        )
        # The id comes back in a Location header, e.g. .../Patient/12/_history/1.
        location = response.headers.get("Content-Location") or response.headers.get("Location")
        if location:
            parts = location.split("/")
            if resource_type in parts[:-1]:
                resource_id = parts[parts.index(resource_type) + 1]
                return f"{resource_type}/{resource_id}", response.status_code == 201
        body = response.json() if response.content else {}
        if body.get("resourceType") == resource_type and body.get("id"):
            return f"{resource_type}/{body['id']}", response.status_code == 201
        raise FhirError(f"POST {resource_type} returned no resource id")

    def update(self, resource: dict) -> dict:
        """Replace a resource. Fails if someone else changed it since it was read."""
        url = f"{self.base_url}/{resource['resourceType']}/{resource['id']}"
        headers = {"Prefer": "return=representation"}
        if version := resource.get("meta", {}).get("versionId"):
            headers["If-Match"] = f'W/"{version}"'
        return self._send("PUT", url, json=resource, headers=headers).json()

    def search(self, resource_type: str, params: dict[str, str]) -> list[dict]:
        """All matching resources, following paging links."""
        url = f"{self.base_url}/{resource_type}"
        query: dict | None = {**params, "_count": "200"}
        found = []
        while url:
            # no-cache stops HAPI from answering with an earlier, stale result set.
            response = self._send("GET", url, params=query, headers={"Cache-Control": "no-cache"})
            bundle = response.json()
            if bundle.get("resourceType") != "Bundle":
                raise FhirError(f"search on {resource_type} did not return a Bundle")
            found += [
                entry["resource"]
                for entry in bundle.get("entry", [])
                if entry["resource"]["resourceType"] == resource_type
            ]
            url = next(
                (link["url"] for link in bundle.get("link", []) if link["relation"] == "next"),
                None,
            )
            query = None  # the next link already carries the query
        return found
