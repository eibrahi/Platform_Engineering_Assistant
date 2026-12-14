"""
Tests für die Freigabe-Knöpfe in der Streamlit-Oberfläche (ui/chat.py).

AppTest führt das Skript wie ein Browser-Besuch aus, nur ohne Browser.
Die API wird nicht gestartet: httpx.get und httpx.post werden durch eine
nachgebaute API (FakeApi) ersetzt. So testen wir nur die Oberfläche.
"""
from pathlib import Path
from unittest.mock import patch

import httpx
from streamlit.testing.v1 import AppTest

# Absoluter Pfad: AppTest löst relative Pfade vom Testordner aus auf, nicht vom Projekt
SCRIPT = str(Path(__file__).parent.parent / 'ui' / 'chat.py')
TIMEOUT = 30  # Sekunden; der erste Durchlauf lädt Streamlit und ist langsam

PROPOSAL = {
    'platform_id': 6,
    'platform_name': 'DBTX_Production',
    'title': 'Test',
    'description': None,
    'severity': 'medium',
}
PROPOSAL_TEXT = (
    "Ich schlage vor, auf DBTX_Production einen Incident anzulegen: 'Test' "
    '(Severity medium). Bitte freigeben oder ablehnen.'
)


def _response(method: str, url: str, status_code: int, body) -> httpx.Response:
    # request= ist nötig, damit raise_for_status() funktioniert
    return httpx.Response(status_code, json=body, request=httpx.Request(method, url))


class FakeApi:
    """
    Antwortet wie die echte API, gesteuert über die Parameter.

    pending:     was GET .../pending-approval liefert
    decide:      (status_code, body) für POST .../approve und .../reject
    """

    def __init__(self, pending=None, decide=(200, None)):
        self.pending = pending
        self.decide = decide
        self.posted = []  # welche URLs per POST aufgerufen wurden

    def get(self, url, **kwargs):
        if url.endswith('/conversations'):
            body = [{'id': 7, 'platform_id': None, 'created_at': '2026-12-14T10:00:00+00:00'}]
        elif url.endswith('/messages'):
            body = [
                {'id': 1, 'role': 'user', 'content': 'Leg einen Incident an',
                 'created_at': '2026-12-14T10:00:00+00:00'},
                {'id': 2, 'role': 'assistant', 'content': PROPOSAL_TEXT,
                 'created_at': '2026-12-14T10:00:01+00:00'},
            ]
        elif url.endswith('/pending-approval'):
            body = self.pending
        else:
            raise AssertionError(f'Unerwarteter GET: {url}')
        return _response('GET', url, 200, body)

    def post(self, url, **kwargs):
        self.posted.append(url)
        if url.endswith('/chat'):
            body = {'conversation_id': 7, 'answer': PROPOSAL_TEXT, 'pending_approval': PROPOSAL}
            return _response('POST', url, 200, body)
        if url.endswith('/approve') or url.endswith('/reject'):
            status_code, body = self.decide
            return _response('POST', url, status_code, body)
        raise AssertionError(f'Unerwarteter POST: {url}')


def _run_app() -> AppTest:
    """Startet die Oberfläche. httpx muss vorher gepatcht sein (with patch ...)."""
    at = AppTest.from_file(SCRIPT, default_timeout=TIMEOUT)
    at.run()
    return at


def _ask_and_get_proposal(at: AppTest) -> AppTest:
    """Stellt eine Frage, deren Antwort ein Vorschlag ist."""
    at.chat_input[0].set_value('Leg für DBTX_Prod einen Incident an: Test').run()
    return at


def _chat_texts(at: AppTest) -> list[str]:
    """Alle Texte, die im Chat stehen, in Reihenfolge."""
    return [m.markdown[0].value for m in at.chat_message]


def _approval_buttons_shown(at: AppTest) -> bool:
    keys = [b.key for b in at.button]
    return 'approve' in keys and 'reject' in keys


def test_approve_proposal():
    """Szenario „Vorschlag freigeben“: Antwort im Chat, Knöpfe weg."""
    api = FakeApi(decide=(200, {
        'conversation_id': 7, 'answer': 'Incident 42 angelegt.', 'pending_approval': None,
    }))
    with patch('httpx.get', api.get), patch('httpx.post', api.post):
        at = _ask_and_get_proposal(_run_app())
        # Nach dem Vorschlag: Knöpfe da, Eingabefeld gesperrt
        assert _approval_buttons_shown(at)
        assert at.chat_input[0].disabled

        at.button(key='approve').click().run()

    assert api.posted[-1].endswith('/conversations/7/approve')
    assert _chat_texts(at)[-1] == 'Incident 42 angelegt.'
    assert not _approval_buttons_shown(at)
    assert not at.chat_input[0].disabled
    assert not at.exception


def test_reject_proposal():
    """Szenario „Vorschlag ablehnen“: Antwort im Chat, Knöpfe weg."""
    api = FakeApi(decide=(200, {
        'conversation_id': 7, 'answer': 'Es wurde nichts angelegt.', 'pending_approval': None,
    }))
    with patch('httpx.get', api.get), patch('httpx.post', api.post):
        at = _ask_and_get_proposal(_run_app())
        at.button(key='reject').click().run()

    assert api.posted[-1].endswith('/conversations/7/reject')
    assert _chat_texts(at)[-1] == 'Es wurde nichts angelegt.'
    assert not _approval_buttons_shown(at)
    assert not at.exception


def test_open_conversation_with_pending_proposal():
    """Szenario „Unterhaltung mit ausstehendem Vorschlag öffnen“."""
    api = FakeApi(pending=PROPOSAL)
    with patch('httpx.get', api.get), patch('httpx.post', api.post):
        at = _run_app()
        # Am Anfang (neue Unterhaltung) gibt es keine Knöpfe
        assert not _approval_buttons_shown(at)

        at.sidebar.button(key='conversation-7').click().run()

    assert _chat_texts(at) == ['Leg einen Incident an', PROPOSAL_TEXT]
    assert _approval_buttons_shown(at)
    assert at.chat_input[0].disabled
    assert not at.exception


def test_approval_forbidden():
    """Szenario „Freigabe verweigert“: Meldung der API, Knöpfe bleiben."""
    api = FakeApi(decide=(403, {'detail': 'Keine Berechtigung zur Freigabe'}))
    with patch('httpx.get', api.get), patch('httpx.post', api.post):
        at = _ask_and_get_proposal(_run_app())
        at.button(key='approve').click().run()

    assert at.error[0].value == 'Keine Berechtigung zur Freigabe'
    assert _approval_buttons_shown(at)
    assert at.chat_input[0].disabled
    assert not at.exception
