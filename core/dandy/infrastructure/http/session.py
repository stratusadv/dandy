import atexit
import threading
import weakref
from http.cookiejar import DefaultCookiePolicy
from weakref import WeakSet

import requests


class _ThreadSessionHolder:
    __slots__ = ('__weakref__', 'generation', 'session')

    def __init__(self, session: requests.Session, generation: int) -> None:
        self.session: requests.Session = session
        self.generation: int = generation


_thread_local = threading.local()
_sessions_lock = threading.Lock()
_active_sessions: WeakSet[requests.Session] = WeakSet()
_session_state = {'generation': 0}


def _get_http_session() -> requests.Session:
    holder: _ThreadSessionHolder | None = getattr(_thread_local, 'holder', None)
    if holder is not None and holder.generation == _session_state['generation']:
        return holder.session

    session = requests.Session()
    # Security boundary: prevent requests from silently inheriting untrusted
    # HTTP_PROXY/REQUESTS_CA_BUNDLE env vars or attaching ~/.netrc credentials.
    session.trust_env = False
    # upstream-documented: a requests.Session persists Set-Cookie across every
    # request it makes, which would leak one request's session identity into
    # unrelated later requests over the shared pool; the empty policy keeps the
    # TCP/TLS pool without the cookie jar.
    session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    with _sessions_lock:
        generation = _session_state['generation']
        _active_sessions.add(session)

    new_holder = _ThreadSessionHolder(session, generation)
    finalizer = weakref.finalize(new_holder, session.close)
    finalizer.atexit = False
    _thread_local.holder = new_holder
    return session


def _close_all_http_sessions() -> None:
    with _sessions_lock:
        _session_state['generation'] += 1
        sessions = list(_active_sessions)
        _active_sessions.clear()

    for session in sessions:
        session.close()


atexit.register(_close_all_http_sessions)
