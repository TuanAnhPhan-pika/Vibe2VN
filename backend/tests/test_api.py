import json
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
PREFS = {"origin": "TP.HCM", "region": "Vũng Tàu", "startAt": "2026-11-23T07:00:00+07:00", "useDemoVideo": True}


def test_multipart_generate_and_provider_truth():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps(PREFS)})
    assert result.status_code == 200, result.text
    plan = result.json()
    assert plan['dataStatus'] == 'fixture'
    assert result.headers['cache-control'] == 'no-store'
    assert plan['days'][0]['returnLeg']['routeStatus'] == 'OK'
    assert client.get('/api/providers/status').json()['providers'][-1]['status'] == 'unavailable'


def test_chat_collects_and_validates_fields():
    draft = {}
    answers = [('origin', 'TP.HCM'), ('region', 'Vũng Tàu'), ('startAt', '23/11/2026 07:00'), ('days', '1 ngày'), ('travelMode', 'Ô tô'), ('maxOneWayKm', '150 km'), ('budgetVnd', '1,5 triệu'), ('travelers', '2 người')]
    for field, answer in answers:
        result = client.post('/api/chat', json={'message': answer, 'draft': draft, 'field': field})
        assert result.status_code == 200, result.text
        data = result.json()
        draft = data['draft']
    assert data['readyToPlan'] and draft['budgetVnd'] == 1500000
    assert draft['startAt'].endswith('+07:00')
    invalid = client.post('/api/chat', json={'message': '8 ngày', 'draft': {}, 'field': 'days'}).json()
    assert invalid['draft']['days'] is None


def test_invalid_preferences_timezone_and_unknown_must_visit():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'startAt': '2026-11-23T07:00:00'})})
    assert result.status_code == 422
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'mustVisit': ['AI invented cafe']})})
    assert result.status_code == 409
    assert result.json()['error']['code'] == 'UNRESOLVED_MUST_VISIT'


def test_required_video_and_demo_coverage():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'useDemoVideo': False})})
    assert result.status_code == 422
    invalid = client.post('/api/chat', json={'message': 'test', 'draft': {'startAt': 'bad-date'}})
    assert invalid.status_code == 422
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'region': 'Hà Nội'})})
    assert result.status_code == 422
