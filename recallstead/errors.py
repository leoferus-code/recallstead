"""One error type for everything the owner should read."""


class Problem(Exception):
    """Something went wrong. The message says what happened and what to do."""


class ChangedMeanwhile(Problem):
    """Another program changed a file while we were about to write it."""
