"""
is_member — whether the signed-in account belongs to a DataSpace organisation.

DataSpace lists only the organisations the caller is a member of, so asking for one by its
slug answers the question in one read. `cds dataspace check` asks it, because DataSpace
refuses uploads to an organisation from an account outside it.
"""

from cds_uploader.graphql import DataSpaceClient
from cds_uploader.queries import MY_ORGANIZATIONS


def is_member(client: DataSpaceClient, organization: str) -> bool:
    answer = client.call(MY_ORGANIZATIONS, {"slug": organization})
    listed = answer.get("organizations") or []
    return any(isinstance(org, dict) and org.get("slug") == organization for org in listed)
