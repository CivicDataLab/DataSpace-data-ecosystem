"""
cds_uploader — turns checked scraper files and metadata.yaml into DataSpace GraphQL calls.

The code defaults to a dry run, which records the exact calls instead of sending them; the
server sends live (DATASPACE_LIVE=true), and `cds upload` always does.
"""
