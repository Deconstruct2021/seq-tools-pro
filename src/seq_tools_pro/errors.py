"""Exit-code exceptions for the command-line tool.

UsageError is a bad invocation (exit 64). ToolError means the command
understood the request and could not finish it (exit 1).
"""


class UsageError(Exception):
    """The command line or the path is wrong."""


class ToolError(Exception):
    """The command ran and could not finish."""
