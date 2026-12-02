from sqlalchemy import select


from app.assistant.tools import MAX_INCIDENTS
from app.models import Platform, Incident
from app.schemas.platform import PlatformRead
from app.schemas.incident import IncidentRead

def snapshot(db):
    """Aktueller Inhalt von platforms und incidents als vergleichbare Listen."""
    db.expire_all()  # nicht aus dem Speicher der Session lesen, sondern frisch aus der DB

    platforms = db.scalars(select(Platform).order_by(Platform.id)).all()
    incidents = db.scalars(select(Incident).order_by(Incident.id)).all()

    return (
        [PlatformRead.model_validate(p).model_dump() for p in platforms],
        [IncidentRead.model_validate(i).model_dump() for i in incidents],
    )


def test_tools_do_not_change_data(db_session, tools):
    # 1. Vorbereiten: zwei Plattformen und Incidents mit verschiedenen Status
    prod = Platform(name='DBTX_Prod', environment='prod')
    dev = Platform(name='DBTX_Dev', environment='dev')
    db_session.add_all([prod, dev])
    db_session.flush()

    db_session.add_all([
        Incident(platform_id=prod.id, title='Job schlägt fehl', severity='high'),
        Incident(platform_id=prod.id, title='Cluster startet nicht', status='resolved'),
        Incident(platform_id=dev.id, title='Langsame Abfragen'),
    ])
    db_session.flush()

    before = snapshot(db_session)

    # 2. Ausführen: jedes Tool mehrmals, mit Treffern und ohne
    tools['list_platforms'].invoke({})
    tools['list_platforms'].invoke({'environment': 'prod'})
    tools['get_platform'].invoke({'platform_id': prod.id})
    tools['get_platform'].invoke({'platform_id': 999999})
    tools['list_incidents'].invoke({})
    tools['list_incidents'].invoke({'platform_id': prod.id, 'status': 'open'})
    tools['list_incidents'].invoke({'severity': 'critical'})  # keine Treffer

    # 3. Prüfen: Anzahl und Inhalt unverändert
    after = snapshot(db_session)
    assert after == before
    assert len(after[0]) == 2 and len(after[1]) == 3  # der Vergleich lief wirklich über Daten


def test_list_platforms_returns_all_sorted_by_id(db_session, tools):
    # 1. Vorbereiten:
    db_session.add_all([
        Platform(name='DBTX_Prod', environment='prod'),
        Platform(name='DBTX_Dev', environment='dev'),
    ])
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_platforms'].invoke({})

    # 3. Prüfen:
    assert {'id', 'name', 'environment', 'status'} <= result[0].keys()
    assert [p['name'] for p in result] == ['DBTX_Prod', 'DBTX_Dev']


def test_list_platforms_filters_by_environment(db_session, tools):
    # 1. Vorbereiten:
    db_session.add_all([
        Platform(name='DBTX_Prod', environment='prod'),
        Platform(name='DBTX_Dev', environment='dev'),
    ])
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_platforms'].invoke({'environment': 'prod'})

    # 3. Prüfen:
    assert [p['name'] for p in result] == ['DBTX_Prod']


def test_get_platform_returns_platform(db_session, tools):
    # 1. Vorbereiten:
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()

    # 2. Ausführen:
    result = tools['get_platform'].invoke({'platform_id': platform.id})

    # 3. Prüfen:
    assert {'id', 'name', 'environment', 'status'} <= result.keys()
    assert result['id'] == platform.id
    assert result['name'] == 'DBTX_Prod'


def test_get_platform_unknown_id_returns_message(db_session, tools):
    # 2. Ausführen:
    result = tools['get_platform'].invoke({'platform_id': 999999})

    # 3. Prüfen:
    assert result == 'Plattform 999999 nicht gefunden'


def test_list_incidents_open_of_platform_newest_first(db_session, tools):
    # 1. Vorbereiten:
    prod = Platform(name='DBTX_Prod', environment='prod')
    dev = Platform(name='DBTX_Dev', environment='dev')
    db_session.add_all([prod, dev])
    db_session.flush()  # jetzt haben prod und dev eine id

    older_open = Incident(platform_id=prod.id, title='älterer offener')
    resolved = Incident(platform_id=prod.id, title='gelöst', status='resolved')
    newer_open = Incident(platform_id=prod.id, title='neuerer offener')
    other_platform = Incident(platform_id=dev.id, title='offen, aber Dev')
    db_session.add_all([older_open, resolved, newer_open, other_platform])
    db_session.flush()  # jetzt haben auch die Incidents ids

    # 2. Ausführen:
    result = tools['list_incidents'].invoke({'platform_id': prod.id, 'status': 'open'})

    # 3. Prüfen:
    assert [i['id'] for i in result] == [newer_open.id, older_open.id]


def test_list_incidents_no_match_returns_empty_list(db_session, tools):
    # 1. Vorbereiten: eine Plattform mit 1 Incident
    prod = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(prod)
    db_session.flush()

    db_session.add(Incident(platform_id=prod.id, title='neuerer offener'))
    db_session.flush()

    # 2. Ausführen:
    result = tools['list_incidents'].invoke({'status': 'resolved'})

    # 3. Prüfen: Muss leere Liste ergeben
    assert result == []


def test_list_incidents_limits_to_50_newest(db_session, tools):
    # 1. Vorbereiten: eine Plattform mit 60 Incidents
    platform = Platform(name='DBTX_Prod', environment='prod')
    db_session.add(platform)
    db_session.flush()

    incidents = [Incident(platform_id=platform.id, title=f'Incident {n}') for n in
                 range(60)]
    db_session.add_all(incidents)
    db_session.flush()  # ids in Listenreihenfolge: incidents[-1] ist der neueste

    # 2. Ausführen
    result = tools['list_incidents'].invoke({'platform_id': platform.id})

    # 3. Prüfen: genau 50, und zwar die neuesten
    assert len(result) == MAX_INCIDENTS
    assert result[0]['id'] == incidents[-1].id  # neuester zuerst
    assert result[-1]['id'] == incidents[10].id  # die 10 ältesten (0 bis 9) fallen
