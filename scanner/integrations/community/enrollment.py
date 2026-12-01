"""Build browser and signed requests for the hosted Discord enrollment flow."""

import base64
import hashlib
import json
from urllib.parse import urlencode


def enrollment_authorization(endpoint, identity, secret: str) -> str:
    parameters = {
        "installationId": identity.installation_id,
        "keyId": identity.key_id,
        "publicKey": base64.b64encode(identity.public_key).decode("ascii"),
        "confirmationHash": hashlib.sha256(
            ("editarr-enrollment-confirmation-v1:" + secret).encode("ascii")
        ).hexdigest(),
    }
    return endpoint.url + "/v1/discord/start?" + urlencode(parameters)


def signed_enrollment_body(identity, state_id: str, secret: str) -> bytes:
    return json.dumps(
        {
            "version": 1,
            "stateId": state_id,
            "installationId": identity.installation_id,
            "confirmationSecret": secret,
        },
        separators=(",", ":"),
    ).encode()
