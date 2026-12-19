"""Compatibility entry point for python -m opspilot.migrate."""

from opspilot.migrations.runner import migrate as migrate
from opspilot.migrations.runner import require_current as require_current
