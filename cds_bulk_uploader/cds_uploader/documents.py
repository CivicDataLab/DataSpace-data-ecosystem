"""
The exact GraphQL documents the uploader sends, one per DataSpace mutation.

Written against DataSpaceBackend's `main` branch (api/schema/dataset_schema.py and
api/schema/resource_schema.py). Mutations built with strawberry_django's
handle_django_errors answer either the object or an OperationInfo with messages, so those
documents ask for both; addDataset and addUpdateDatasetMetadata answer a MutationResponse
with `success` and `errors`; deleteFileResource answers true. updateFileResourceSchema
(DataSpaceBackend dev, api/schema/resource_schema.py) sets the descriptions of a resource's
column table, matched by the ids of its rows.
"""

_OPERATION_INFO = "... on OperationInfo { messages { kind message field } }"
_MUTATION_ERRORS = "success errors { nonFieldErrors fieldErrors { field messages } }"

ADD_DATASET = f"""
mutation AddDataset {{
  addDataset {{ {_MUTATION_ERRORS} data {{ id }} }}
}}
"""

UPDATE_DATASET = f"""
mutation UpdateDataset($input: UpdateDatasetInput!) {{
  updateDataset(updateDatasetInput: $input) {{ ... on TypeDataset {{ id }} {_OPERATION_INFO} }}
}}
"""

ADD_UPDATE_DATASET_METADATA = f"""
mutation AddUpdateDatasetMetadata($input: UpdateMetadataInput!) {{
  addUpdateDatasetMetadata(updateMetadataInput: $input) {{ {_MUTATION_ERRORS} data {{ id }} }}
}}
"""

CREATE_FILE_RESOURCES = """
mutation CreateFileResources($input: CreateFileResourceInput!) {
  createFileResources(fileResourceInput: $input) { id name }
}
"""

UPDATE_FILE_RESOURCE = f"""
mutation UpdateFileResource($input: UpdateFileResourceInput!) {{
  updateFileResource(fileResourceInput: $input) {{
    ... on TypeResource {{ id name }} {_OPERATION_INFO}
  }}
}}
"""

UPDATE_FILE_RESOURCE_SCHEMA = f"""
mutation UpdateFileResourceSchema($input: SchemaUpdateInput!) {{
  updateFileResourceSchema(schemaUpdateInput: $input) {{
    ... on TypeResource {{ id }} {_OPERATION_INFO}
  }}
}}
"""

DELETE_FILE_RESOURCE = """
mutation DeleteFileResource($resourceId: UUID!) {
  deleteFileResource(resourceId: $resourceId)
}
"""

PUBLISH_DATASET = f"""
mutation PublishDataset($datasetId: UUID!) {{
  publishDataset(datasetId: $datasetId) {{ ... on TypeDataset {{ id status }} {_OPERATION_INFO} }}
}}
"""

UN_PUBLISH_DATASET = f"""
mutation UnPublishDataset($datasetId: UUID!) {{
  unPublishDataset(datasetId: $datasetId) {{ ... on TypeDataset {{ id status }} {_OPERATION_INFO} }}
}}
"""

DOCUMENTS = {
    "addDataset": ADD_DATASET,
    "updateDataset": UPDATE_DATASET,
    "addUpdateDatasetMetadata": ADD_UPDATE_DATASET_METADATA,
    "createFileResources": CREATE_FILE_RESOURCES,
    "updateFileResource": UPDATE_FILE_RESOURCE,
    "updateFileResourceSchema": UPDATE_FILE_RESOURCE_SCHEMA,
    "deleteFileResource": DELETE_FILE_RESOURCE,
    "publishDataset": PUBLISH_DATASET,
    "unPublishDataset": UN_PUBLISH_DATASET,
}
