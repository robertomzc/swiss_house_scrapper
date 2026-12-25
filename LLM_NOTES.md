# Project notes

This project reads property sale alerts from email and stores them as structured listing records.

The main flow is:
1. connect to Gmail
2. read the configured label
3. pick the parser for the sending site and parse the alert
4. normalize the result into a `Listing`
5. save or update the listing in JSON storage, then mark the email as processed
6. generate the dashboard

The current implementation is intentionally small and focused on reliability rather than complexity.
