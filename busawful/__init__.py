"""busawful — NYC bus reliability recorder.

Layer 1 of the project: continuously capture MTA Bus Time GTFS-realtime feeds
into date-partitioned storage. Later layers (the per-stop awfulness metric, the
map, and the delay predictor) build on the data this package collects.
"""

__version__ = "0.1.0"
