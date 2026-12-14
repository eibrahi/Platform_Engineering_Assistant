from app.models import Incident, Platform
from app.services import incidents as incident_service
from app.services import platforms as platform_service


def test_list_incidents_with_limit_returns_newest(db_session):
    # 1. Vorbereiten: eine Plattform und drei Incidents
    platform = Platform(name='svc-test', environment='dev')
    db_session.add(platform)
    db_session.flush()  # INSERT abschicken, jetzt hat platform eine id

    first = Incident(platform_id=platform.id, title='erster')
    second = Incident(platform_id=platform.id, title='zweiter')
    third = Incident(platform_id=platform.id, title='dritter')
    db_session.add_all([first, second, third])
    db_session.flush()  # jetzt haben auch die Incidents ids

    # 2. Ausführen: den Service direkt aufrufen
    result = incident_service.list_incidents(db_session, platform_id=platform.id, limit=2)

    # 3. Prüfen: genau zwei, und zwar die neuesten zuerst
    assert [i.id for i in result] == [third.id, second.id]


def test_get_platform_unknown_id_returns_none(db_session):
    # 2. Ausführen: den Service direkt aufrufen
    result = platform_service.get_platform(db_session, platform_id=999999)

    assert result is None


def test_create_incident_starts_open(db_session):
    """Gültiger Incident: bekommt eine id und status 'open'."""
    platform = Platform(name='svc-create', environment='prod')
    db_session.add(platform)
    db_session.flush()

    incident = incident_service.create_incident(
        db_session, platform_id=platform.id, title='Job schlägt fehl', severity='high'
    )

    # flush() im Service hat die id schon vergeben
    assert incident.id is not None
    assert incident.status == 'open'
    assert incident.severity == 'high'
    assert incident.platform_id == platform.id


def test_create_incident_unknown_platform_returns_none(db_session):
    """Unbekannte Plattform: None, und es wurde nichts angelegt."""
    count_before = db_session.query(Incident).count()

    result = incident_service.create_incident(db_session, platform_id=999999, title='egal')

    assert result is None
    # Zählen statt "nichts prüfen": beweist, dass wirklich kein Incident entstanden ist
    assert db_session.query(Incident).count() == count_before
