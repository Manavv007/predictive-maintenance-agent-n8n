"""Application operations. The transport handles authentication and encoding."""
import re

from .core import Invalid, claim, delivered, ingest, transition
from .store import overview
from . import adaptive, groups, quality


class MissingRoute(Invalid):
    status = 404


def dispatch(store, path, post, body=None):
    match = re.fullmatch(r'/v1/tickets/([0-9]{1,10})', path)
    with store.transaction(read=not post) as query:
        if not post and path == '/v1/overview':
            return dict(overview(query), quality=quality.overview(query)['streams'],
                        baselines=adaptive.overview(query), groups=groups.overview(query,False))
        if path == '/v1/groups':
            return groups.configure(query,body) if post else dict(groups=groups.overview(query),
                                                                profiles=groups.PROFILES)
        if path == '/v1/baselines':
            return adaptive.approve(query, body) if post else adaptive.overview(query)
        if not post and path == '/v1/quality':
            return quality.overview(query)
        if post and path == '/v1/sensors':
            return quality.register(query, body)
        if post and path == '/v1/ingest':
            return ingest(query, body)
        if post and match:
            return transition(query, int(match[1]), body.get('status'))
        if post and path == '/v1/alerts/claim':
            return claim(query)
        if post and path == '/v1/alerts/sent':
            return delivered(query, body.get('lease'))
        raise MissingRoute('Unknown route')
