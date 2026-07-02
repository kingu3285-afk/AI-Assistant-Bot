"""
In-memory stats counters.

These reset on bot restart. For persistence, swap with a DB or file-based store.
"""

images_generated: int = 0
images_edited: int = 0
users: set[int] = set()
