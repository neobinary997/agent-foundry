from typing import TYPE_CHECKING

from opspilot.queue import Entry
from opspilot.storage import Base as Base
from opspilot.storage import DatabaseStore as DatabaseStore
from opspilot.storage import Diagnosis as Diagnosis
from opspilot.storage import Question as Question
from opspilot.storage import authorized as authorized
from opspilot.storage import reserve as reserve

from .service import Ask as Ask
from .service import Diagnose as Diagnose
from .service import Identity as Identity
from .service import Record as Record
from .service import SessionService as SessionService
from .service import Start as Start

metadata = Base.metadata
Entry.metadata.tables[Entry.__tablename__].to_metadata(metadata)

# Keep the legacy HTTP entry point lazy for non-web consumers.
if TYPE_CHECKING:
    from .http import create_app as create_app
else:

    def __getattr__(name: str) -> object:
        if name == "create_app":
            from .http import create_app

            return create_app
        raise AttributeError(name)
