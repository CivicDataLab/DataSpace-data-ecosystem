"""
The read-only GraphQL queries the uploader uses to recover after a crash, to see whether a
person has published a dataset, to read the column table DataSpace built for a resource
(its row ids are needed to describe the columns, and change whenever DataSpace rebuilds it),
to check the signed-in account's organisations, and to rebuild a lost ledger. Every call
carries the organisation header, so DataSpace lists that organisation's datasets.
"""

PAGE_SIZE = 50

DRAFT_DATASETS = """
query DraftDatasets($pagination: OffsetPaginationInput) {
  datasets(filters: {status: DRAFT}, order: {created: DESC}, pagination: $pagination) {
    id title created
  }
}
"""

DATASET_STATUS = """
query DatasetStatus($datasetId: UUID!) {
  getDataset(datasetId: $datasetId) { id status }
}
"""

MY_ORGANIZATIONS = """
query MyOrganizations($slug: String) {
  organizations(slug: $slug) { slug }
}
"""

DATASET_RESOURCES = """
query DatasetResources($datasetId: UUID!) {
  datasetResources(datasetId: $datasetId) { id name }
}
"""

RESOURCE_SCHEMA = """
query ResourceSchema($resourceId: UUID!) {
  resourceById(resourceId: $resourceId) { id schema { id fieldName format } }
}
"""

ORGANIZATION_DATASETS = """
query OrganizationDatasets($pagination: OffsetPaginationInput) {
  datasets(order: {created: ASC}, pagination: $pagination) {
    id
    status
    metadata { metadataItem { label } value }
    resources { id name fileDetails { file { name } size format } }
  }
}
"""
