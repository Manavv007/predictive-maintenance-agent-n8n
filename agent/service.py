"""Application operations. The transport handles authentication and encoding."""
import re

from .core import Invalid, claim, delivered, ingest, transition
from .store import overview


class MissingRoute(Invalid):
    status = 404


def dispatch(store, path, post, body=None):
    match = re.fullmatch(r'/v1/tickets/([0-9]{1,10})', path)
    with store.transaction(read=not post) as query:
        if not post and path == '/v1/overview':
            return overview(query)
        if post and path == '/v1/ingest':
            return ingest(query, body)
        if post and match:
            return transition(query, int(match[1]), body.get('status'))
        if post and path == '/v1/alerts/claim':
            return claim(query)
        if post and path == '/v1/alerts/sent':
            return delivered(query, body.get('lease'))
        raise MissingRoute('Unknown route')
