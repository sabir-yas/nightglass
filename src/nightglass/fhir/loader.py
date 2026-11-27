"""Load generated resources, swapping local references for server ids."""

from nightglass.fhir.builders import SYNTH_ID
from nightglass.fhir.client import FhirClient


def _resolve(node, ids: dict[str, str]):
    if isinstance(node, dict):
        resolved = {key: _resolve(value, ids) for key, value in node.items()}
        if "reference" in node:
            if node["reference"] not in ids:
                raise ValueError(f"reference to a resource not yet loaded: {node['reference']}")
            resolved["reference"] = ids[node["reference"]]
        return resolved
    if isinstance(node, list):
        return [_resolve(value, ids) for value in node]
    return node


def load(client: FhirClient, resources: list[dict]) -> tuple[int, int]:
    """Conditionally create each resource in order. Returns (created, already present).

    Existing resources are left untouched: recreate the server to pick up scenario edits.
    """
    ids: dict[str, str] = {}
    created = 0
    for resource in resources:
        key = next(i["value"] for i in resource["identifier"] if i["system"] == SYNTH_ID)
        ref, is_new = client.create_if_absent(_resolve(resource, ids), SYNTH_ID, key)
        ids[f"{resource['resourceType']}/{key}"] = ref
        created += is_new
    return created, len(resources) - created
