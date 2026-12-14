from datetime import datetime

import httpx
import streamlit as st

API_URL = 'http://localhost:8000/api/assistant'
USER_ID = 1  # Übergangslösung bis zum Login, wie der Header in der API
HEADERS = {'X-User-Id': str(USER_ID)}


def api_get(path: str):
    response = httpx.get(f'{API_URL}{path}', headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()


def format_time(iso_text: str) -> str:
    # Die API liefert UTC; astimezone() rechnet in die Zeit deines Rechner um
    return datetime.fromisoformat(iso_text).astimezone().strftime('%d.%m. %H:%M')


def decide(action: str) -> None:
    """
    Schickt die Entscheidung ('approve' oder 'reject') an die API.

    Bei Erfolg kommt die Antwort des Assistenten in den Verlauf, und die Seite
    wird neu aufgebaut: ohne Knöpfe, mit freiem Eingabefeld. Lehnt die API ab
    (403 keine Berechtigung, 409 nichts wartet), zeigen wir ihre Meldung, und
    die Knöpfe bleiben stehen.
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
    response.raise_for_status()
    data = response.json()
    st.session_state.messages.append({'role': 'assistant', 'content': data['answer']})
    # Schlägt der Assistent gleich wieder etwas vor, bleiben die Knöpfe
    st.session_state.pending = data['pending_approval']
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

    st.session_state.messages.append({'role': 'assistant', 'content': data['answer']})
    st.session_state.pending = data['pending_approval']
    # Neu aufbauen, wenn die Seitenleiste die neue Unterhaltung zeigen soll
    # oder wenn Knöpfe erscheinen und das Eingabefeld gesperrt werden muss
    if is_new or st.session_state.pending is not None:
        st.rerun()
