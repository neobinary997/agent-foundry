from typing import TYPE_CHECKING

# Keep the legacy HTTP entry point lazy for non-web consumers.
if TYPE_CHECKING:
    from opspilot.report_api import install as install
else:

    def __getattr__(name: str) -> object:
        if name == "install":
            from opspilot.report_api import install

            return install
        raise AttributeError(name)
