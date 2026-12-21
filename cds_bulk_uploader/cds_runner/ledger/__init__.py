"""
The run ledger: one SQLite database on the server (/var/lib/cds/ledger.db) recording every
scraper's last success, the queue of runs, each file's verdict and upload, and the ids of
everything we created on DataSpace. Docs: ../architecture.md
"""
