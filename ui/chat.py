from datetime import datetime

import httpx
import streamlit as st

API_URL = 'http://localhost:8000/api/assistant'
USER_ID = 1  # Übergangslösung bis zum Login, wie der Header in der API
HEADERS = {'X-User-Id': str(USER_ID)}
# So viele Terraform-Blöcke bzw. YAML-Schlüssel nennt eine Quellenangabe höchstens
MAX_LABEL_ITEMS = 3


def api_get(path: str):
    response = httpx.get(f'{API_URL}{path}', headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()


def format_time(iso_text: str) -> str:
    # Die API liefert UTC; astimezone() rechnet in die Zeit deines Rechner um
    return datetime.fromisoformat(iso_text).astimezone().strftime('%d.%m. %H:%M')


def source_label(source: dict) -> str:
    """
    Quellenangabe wie 'Repo › Pfad › Überschrift'.

    Gleiche Regel wie hit_label() in app/services/search.py. Die Oberfläche darf aber
    nichts aus app/ importieren (sie spricht nur HTTP), deshalb hier ein zweites Mal.
    """
    parts = [source['source'], source['path']]
    meta = source.get('meta') or {}
    if headings := meta.get('headings'):
        parts.extend(headings)
    elif items := meta.get('blocks') or meta.get('keys'):
        shown = ', '.join(items[:MAX_LABEL_ITEMS])
        parts.append(shown + (', …' if len(items) > MAX_LABEL_ITEMS else ''))
    return ' › '.join(parts)


def show_sources(sources: list[dict] | None) -> None:
    """Aufklappbare Liste der Quellen unter einer Antwort; ohne Quellen nichts."""
    if not sources:
        return
    with st.expander(f'Quellen ({len(sources)})'):
        lines = []
        for source in sources:
            label = source_label(source)
            # Ohne Commit gibt es keinen Link, dann nur der Text
            text = f"[{label}]({source['url']})" if source.get('url') else label
            lines.append(f"- {text} · Ähnlichkeit {source['similarity']:.2f}")
        st.markdown('\n'.join(lines))


def decide(action: str) -> None:
    """
    Schickt die Entscheidung ('approve' oder 'reject') an die API.

    Bei Erfolg kommt die Antwort des Assistenten in den Verlauf, und die Seite
    wird neu aufgebaut: ohne Knöpfe, mit freiem Eingabefeld. Lehnt die API ab
    (403 keine Berechtigung, 409 nichts wartet), zeigen wir ihre Meldung, und
    die Knöpfe bleiben stehen. Bei einem Serverfehler (5xx) fragen wir nach,
    ob der Vorschlag noch wartet, siehe _handle_server_error.
    """
    with st.spinner('Wird ausgeführt …'):
        response = httpx.post(
            f'{API_URL}/conversations/{st.session_state.conversation_id}/{action}',
            headers=HEADERS,
            timeout=60,
        )
    if response.status_code in (403, 409):
        st.error(response.json()['detail'])
        return
    if response.status_code >= 500:
        _handle_server_error()
        return
    response.raise_for_status()
    data = response.json()
    st.session_state.messages.append({'role': 'assistant', 'content': data['answer']})
    # Schlägt der Assistent gleich wieder etwas vor, bleiben die Knöpfe
    st.session_state.pending = data['pending_approval']
    st.rerun()


def _handle_server_error() -> None:
    """
    Die Entscheidung ist mit 5xx gescheitert. Ob sie trotzdem ausgeführt wurde,
    weiß nur die API: Wartet der Vorschlag noch, war es vor dem Tool. Wartet
    nichts mehr, lief das Tool schon, und erst die Antwort des Assistenten fehlt.
    """
    pending = api_get(f'/conversations/{st.session_state.conversation_id}/pending-approval')
    if pending is not None:
        # Nichts ist passiert: Meldung zeigen, die Knöpfe bleiben (kein rerun)
        st.error('Fehler bei der Entscheidung. Bitte erneut versuchen.')
        return
    # Ausgeführt, aber ohne Antwort: Knöpfe weg, Eingabefeld frei.
    # Die Meldung geht über session_state, denn st.rerun() verwirft alles,
    # was in diesem Durchlauf schon angezeigt wurde.
    st.session_state.notice = (
        'Die Entscheidung wurde ausgeführt, aber der Assistent konnte nicht antworten.'
    )
    st.session_state.pending = None
    st.rerun()


st.title('Platform Engineering Assistant')

# 1. Gedächtnis der Seite anlegen (nur beim allerersten Durchlauf)
if 'conversation_id' not in st.session_state:
    st.session_state.conversation_id = None
if 'messages' not in st.session_state:
    st.session_state.messages = []
# Vorschlag, der auf Freigabe wartet (dict aus pending_approval), sonst None
if 'pending' not in st.session_state:
    st.session_state.pending = None

# Seitenleiste: Unterhaltungen wählen oder neu starten
with st.sidebar:
    st.header('Unterhaltungen')

    if st.button('➕ Neue Unterhaltung', width='stretch'):
        st.session_state.conversation_id = None
        st.session_state.messages = []
        st.session_state.pending = None

    for conversation in api_get('/conversations'):
        is_current = conversation['id'] == st.session_state.conversation_id
        if st.button(
                f"#{conversation['id']} · {format_time(conversation['created_at'])}",
                key=f"conversation-{conversation['id']}",
                type='primary' if is_current else 'secondary',
                width='stretch',
        ):
            st.session_state.conversation_id = conversation['id']
            st.session_state.messages = api_get(f"/conversations/{conversation['id']}/messages")
            # Wartet in dieser Unterhaltung ein Vorschlag? Dann gleich die Knöpfe zeigen
            st.session_state.pending = api_get(
                f"/conversations/{conversation['id']}/pending-approval"
            )

# 2. Bisherigen Verlauf anzeigen (bei JEDEM Durchlauf, sonst wäre er weg)
for message in st.session_state.messages:
    with st.chat_message(message['role']):
        st.markdown(message['content'])
        # Nur Antworten aus dieser Sitzung haben Quellen; der Verlauf aus der API
        # (/messages) kennt sie nicht, dort fehlt der Schlüssel
        show_sources(message.get('sources'))

# Hinweis aus dem letzten Durchlauf einmal zeigen; pop() löscht ihn dabei
if notice := st.session_state.pop('notice', None):
    st.warning(notice)

# 3. Wartet ein Vorschlag? Dann Knöpfe unter dem Verlauf
if st.session_state.pending is not None:
    approve_col, reject_col = st.columns(2)
    if approve_col.button('✅ Freigeben', key='approve', type='primary', width='stretch'):
        decide('approve')
    if reject_col.button('❌ Ablehnen', key='reject', width='stretch'):
        decide('reject')

# 4. Neue Eingabe verarbeiten. Gesperrt, solange ein Vorschlag wartet:
#    Die API würde sonst mit 409 "Freigabe ausstehend" antworten.
if prompt := st.chat_input(
        'Frag den Assistenten',
        disabled=st.session_state.pending is not None,
):
    is_new = st.session_state.conversation_id is None
    st.session_state.messages.append({'role': 'user', 'content': prompt})
    with st.chat_message('user'):
        st.markdown(prompt)

    with st.chat_message('assistant'):
        with st.spinner('Denke nach …'):
            response = httpx.post(
                f'{API_URL}/chat',
                json={'conversation_id': st.session_state.conversation_id, 'message': prompt},
                headers=HEADERS,
                timeout=60,
            )
        response.raise_for_status()
        data = response.json()
        st.session_state.conversation_id = data['conversation_id']
        st.markdown(data['answer'])
        show_sources(data['sources'])

    # Die Quellen kommen mit in den Verlauf der Seite, damit sie bei jedem Neuaufbau
    # unter IHRER Antwort stehen bleiben
    st.session_state.messages.append(
        {'role': 'assistant', 'content': data['answer'], 'sources': data['sources']}
    )
    st.session_state.pending = data['pending_approval']
    # Neu aufbauen, wenn die Seitenleiste die neue Unterhaltung zeigen soll
    # oder wenn Knöpfe erscheinen und das Eingabefeld gesperrt werden muss
    if is_new or st.session_state.pending is not None:
        st.rerun()
