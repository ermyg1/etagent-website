"""Offline destination contract. No transport, credentials or publication authority."""
import json

ACCOUNT_ID = "78e12d3595b3668c0b6a4a6d625162aa"
ACCOUNT_NAME = "E.T Agent"
PROJECT = "etagent-website"
HOSTNAME = "etagent-website.pages.dev"
REPOSITORY = "ermyg1/etagent-website"
REF = "refs/heads/main"
PROJECT_URL = ("https://api.cloudflare.com/client/v4/accounts/"
               + ACCOUNT_ID + "/pages/projects/" + PROJECT)
ACCOUNT_URL = "https://api.cloudflare.com/client/v4/accounts/" + ACCOUNT_ID
MAX_RESPONSE_BYTES = 1024 * 1024


class DestinationError(ValueError):
    """A destination requirement was not satisfied."""


def require(condition, reason):
    if not condition:
        raise DestinationError(reason)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON field")
        result[key] = value
    return result


def invalid_constant(_value):
    raise DestinationError("non-standard JSON constant")


def result_object(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_RESPONSE_BYTES,
            "invalid response size or type")
    try:
        envelope = json.loads(raw.decode("utf-8"),
                              object_pairs_hook=unique_object,
                              parse_constant=invalid_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise DestinationError("invalid response JSON") from None
    require(type(envelope) is dict, "invalid response envelope")
    require(envelope.get("success") is True, "API success not established")
    require(envelope.get("errors") == [], "API errors not absent")
    require(type(envelope.get("result")) is dict, "invalid API result")
    return envelope["result"]


def validate_destination(*, repository, ref, account_url, project_url,
                         account_status, project_status,
                         account_response, project_response):
    """Check supplied evidence only; does not authenticate its origin or freshness.

    URLs and HTTP statuses are supplied by the caller, not trusted transport
    observations. D04 must establish those observations independently.
    An explicit null source is required pending live schema confirmation.
    """
    require(repository == REPOSITORY and ref == REF, "unexpected source context")
    require(account_url == ACCOUNT_URL and project_url == PROJECT_URL,
            "unexpected endpoint")
    require(type(account_status) is int and account_status == 200 and
            type(project_status) is int and project_status == 200,
            "unexpected HTTP status")
    account = result_object(account_response)
    project = result_object(project_response)
    require(account.get("id") == ACCOUNT_ID and account.get("name") == ACCOUNT_NAME,
            "unexpected account identity")
    require(project.get("name") == PROJECT and project.get("subdomain") == HOSTNAME,
            "unexpected project identity")
    require("source" in project and project["source"] is None,
            "direct upload source not established")
    # This is a pre-migration baseline, not a general custom-domain policy.
    require(type(project.get("domains")) is list and
            all(type(domain) is str for domain in project["domains"]) and
            project["domains"] in ([], [HOSTNAME]),
            "unexpected domain configuration")
    return {
        "classification": "offline-destination-contract-check",
        "account_id": ACCOUNT_ID,
        "project": PROJECT,
        "hostname": HOSTNAME,
        "contract_match": True,
        "live_destination_verified": False,
        "publication_authorised": False,
        "publication_performed": False,
    }
