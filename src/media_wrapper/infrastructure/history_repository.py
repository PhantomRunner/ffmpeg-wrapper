"""History of the versions before the queue database. It is imported once and never written."""
from media_wrapper.domain.history_document import history_entries
from media_wrapper.infrastructure.json_documents import read_document

HISTORY_LIMIT = 32 * 1048576


def read_history(path):
    return history_entries(read_document(path, limit=HISTORY_LIMIT))
