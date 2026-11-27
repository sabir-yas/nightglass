"""An in-memory FHIR server behind an httpx transport.

Tests run the real client against it, so headers, paging and error handling are all
exercised. It supports only what Nightglass uses and rejects anything else.
"""

import json
from urllib.parse import parse_qs

import httpx

PAGE_SIZE = 50


class FakeFhir:
    def __init__(self, page_size: int = PAGE_SIZE):
        self.resources: dict[str, dict] = {}  # "Type/id" -> resource
        self.page_size = page_size
        self._next_id = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        resource_type = request.url.path.rstrip("/").split("/")[-1]
        if request.method == "POST":
            return self._create(request, resource_type)
        if request.method == "GET":
            return self._search(request, resource_type)
        if request.method == "PUT":
            return self._update(request, "/".join(request.url.path.split("/")[-2:]))
        return _error(405, f"unsupported method {request.method}")

    def _update(self, request: httpx.Request, ref: str) -> httpx.Response:
        current = self.resources.get(ref)
        if current is None:
            return _error(404, f"{ref} does not exist")
        resource = json.loads(request.content)
        if f"{resource.get('resourceType')}/{resource.get('id')}" != ref:
            return _error(400, "the body does not match the URL")
        if missing := [r for r in _references(resource) if r not in self.resources]:
            return _error(400, f"unknown reference {missing[0]}")
        version = current["meta"]["versionId"]
        if request.headers.get("If-Match", f'W/"{version}"') != f'W/"{version}"':
            return _error(409, "version conflict")
        resource.setdefault("meta", {})["versionId"] = str(int(version) + 1)
        self.resources[ref] = resource
        return self._reply(200, resource)

    def _matches(self, resource_type: str, params: dict[str, str]) -> list[dict]:
        found = [r for r in self.resources.values() if r["resourceType"] == resource_type]
        for name, value in params.items():
            system, _, code = value.partition("|")
            if name == "identifier":
                found = [
                    r
                    for r in found
                    if any(
                        i["system"] == system and i["value"] == code
                        for i in r.get("identifier", [])
                    )
                ]
            elif name == "_tag":
                found = [
                    r
                    for r in found
                    if any(
                        t["system"] == system and t["code"] == code
                        for t in r.get("meta", {}).get("tag", [])
                    )
                ]
            else:
                raise ValueError(f"unsupported search parameter {name}")
        return found

    def _create(self, request: httpx.Request, resource_type: str) -> httpx.Response:
        resource = json.loads(request.content)
        if resource.get("resourceType") != resource_type:
            return _error(400, "resourceType does not match the URL")
        # Like HAPI, refuse references to resources that do not exist.
        missing = [ref for ref in _references(resource) if ref not in self.resources]
        if missing:
            return _error(400, f"unknown reference {missing[0]}")
        condition = request.headers.get("If-None-Exist")
        if condition:
            params = {k: v[0] for k, v in parse_qs(condition).items()}
            matches = self._matches(resource_type, params)
            if len(matches) > 1:
                return _error(412, "conditional create matched more than one resource")
            if matches:
                return self._reply(200, matches[0])
        self._next_id += 1
        resource["id"] = str(self._next_id)
        resource.setdefault("meta", {})["versionId"] = "1"
        self.resources[f"{resource_type}/{resource['id']}"] = resource
        return self._reply(201, resource)

    def _reply(self, status: int, resource: dict) -> httpx.Response:
        location = f"{resource['resourceType']}/{resource['id']}/_history/1"
        return httpx.Response(status, json=resource, headers={"Content-Location": location})

    def _search(self, request: httpx.Request, resource_type: str) -> httpx.Response:
        params = dict(request.url.params)
        offset = int(params.pop("_offset", "0"))
        params.pop("_count", None)
        try:
            found = self._matches(resource_type, params)
        except ValueError as error:
            return _error(400, str(error))
        page = found[offset : offset + self.page_size]
        bundle = {"resourceType": "Bundle", "type": "searchset", "entry": [], "link": []}
        bundle["entry"] = [{"resource": json.loads(json.dumps(r))} for r in page]
        if offset + self.page_size < len(found):
            url = request.url.copy_set_param("_offset", str(offset + self.page_size))
            bundle["link"] = [{"relation": "next", "url": str(url)}]
        return httpx.Response(200, json=bundle)


def _references(node):
    if isinstance(node, dict):
        if isinstance(node.get("reference"), str):
            yield node["reference"]
        for value in node.values():
            yield from _references(value)
    elif isinstance(node, list):
        for value in node:
            yield from _references(value)


def _error(status: int, message: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": "processing", "diagnostics": message}],
        },
    )
