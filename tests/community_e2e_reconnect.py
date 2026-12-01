"""Reconnect using the real enrollment service and disposable Discord accounts."""

from tests.community_e2e_workflows import control


def reconnect_missing_registration(configuration, directory, stack, installation):
    """A stale local registration joins the contributor of the verified Discord user."""
    subject = "1554889314549243991"
    stale = installation(directory / "stale-registration", configuration["local"])
    stack.callback(stale.close)
    original = stale.enroll(configuration["control"], subject)["profile"]
    assert control(
        configuration,
        "forget-test-registration",
        contributorId=original["contributorId"],
        installationId=original["installationId"],
    )["forgotten"]

    current = installation(directory / "current-registration", configuration["local"])
    stack.callback(current.close)
    registered = current.enroll(configuration["control"], subject)["profile"]
    assert registered["contributorId"] != original["contributorId"]
    assert stale.request("GET", "/api/community/connection", expected=409)["code"] == "key_inactive"

    recovery = stale.request(
        "POST",
        "/api/community/keys/recovery/start",
        {"old_key_id": original["keyId"], "confirmed": True},
    )
    assert control(configuration, "recovery-refusal", url=recovery["authorizationUrl"]) == {
        "error": {"code": "recovery_required"},
    }
    reconnect = stale.request("POST", "/api/community/reconnect/start", {"confirmed": True})
    pending = reconnect["pendingReconnect"]
    assert pending["installationId"] not in {
        original["installationId"],
        registered["installationId"],
    }
    assert stale.request("GET", "/api/community/connection/status")["profile"] == original
    grant = control(configuration, "oauth", subject=subject, url=reconnect["authorizationUrl"])

    # The real service accepts the enrollment once. Simulate a response loss and restart.
    endpoint = "/v1/enrollments/complete"
    stale.lose_responses(endpoint)
    body = {"state_id": grant["stateId"], "confirmed": True}
    lost = stale.request("POST", "/api/community/reconnect/complete", body, expected=503)
    assert lost == {"code": "network_unavailable", "retryable": True}
    stale.restart()
    resumed = stale.request("GET", "/api/community/reconnect")
    assert resumed["pendingReconnect"]["stateId"] == grant["stateId"]
    installed = stale.request("POST", "/api/community/reconnect/complete", body)
    assert installed["pendingReconnect"] is None
    assert installed["profile"]["contributorId"] == registered["contributorId"]
    assert installed["profile"]["keyId"] == pending["keyId"]
    assert stale.request("GET", "/api/community/connection")["profile"] == installed["profile"]
    assert current.request("GET", "/api/community/connection")["profile"] == registered
    attempts = [
        attempt for attempt in stale.wire(endpoint) if attempt["operation"] == grant["stateId"]
    ]
    assert len(attempts) >= 2 and len({attempt["digest"] for attempt in attempts}) == 1
