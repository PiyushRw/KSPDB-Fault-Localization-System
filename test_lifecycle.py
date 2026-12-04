from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from api_fastapi import create_fastapi_app
from ingest import IngestPipeline, PoleState, ScheduledOutage
from localize import Fault, PoleRec
from simulator import EventType, TelemetrySimulator, create_dt_fault
from tickets import TicketManager, TicketStatus


class LifecycleTests(TestCase):
    def setUp(self):
        self.pipeline = IngestPipeline([PoleRec('P1', 0, 0, 'D1', 'F1', 1, None, None)], {'D1': (0, 0)})
        self.tickets = TicketManager(self.pipeline)
        poles = [SimpleNamespace(pole_id='P1', device_id='sensor', dt_id='D1', feeder_id='F1')]
        self.sim = TelemetrySimulator(poles, [SimpleNamespace(dt_id='D1')], [],
                                      {'P1': {'dt_id': 'D1', 'feeder_id': 'F1', 'true_parent': None}})
        self.sim.devices['sensor'].is_online = True
        self.client = TestClient(create_fastapi_app(self.pipeline, self.tickets, self.sim, {}))

    def telemetry(self, seq, energized=True):
        return self.pipeline.ingest({'device_id': 'sensor', 'pole_id': 'P1', 'seq': seq,
                                     'energized': energized, 'event': 'heartbeat'})

    def ticket(self, affected=None):
        return self.tickets.create_from_fault(Fault('F', 'D1', 'F1', 'dt', None, None, 0, 0,
                                                    None, 1, 1, 'recorded', 'fixture', affected or ['P1']))

    def resolve(self, ticket):
        self.tickets.acknowledge(ticket.ticket_id)
        self.tickets.assign_crew(ticket.ticket_id, 'crew')
        self.tickets.resolve(ticket.ticket_id)

    def test_verification_requires_fresh_live_evidence(self):
        self.telemetry(1)
        t = self.ticket()
        self.resolve(t)
        self.pipeline.snapshots['P1'].last_received = t.created_at  # Clock resolution may tie.
        self.assertFalse(self.telemetry(1))  # A duplicate cannot refresh evidence.
        with self.assertRaises(ValueError):
            self.tickets.verify(t.ticket_id)
        with patch('ingest.datetime', wraps=datetime) as ingest_clock:
            ingest_clock.now.return_value = t.created_at
            self.assertTrue(self.telemetry(2))
        self.tickets.verify(t.ticket_id)
        self.assertEqual(t.status, TicketStatus.VERIFIED)

    def test_verification_rejects_dark_unknown_missing_empty_and_expired(self):
        t = self.ticket()
        t.created_at -= timedelta(hours=2)
        self.resolve(t)
        self.telemetry(1)
        snap = self.pipeline.snapshots['P1']
        for state, affected, age in [
            (PoleState.DARK, ['P1'], 0), (PoleState.UNKNOWN, ['P1'], 0),
            (PoleState.LIVE, ['missing'], 0), (PoleState.LIVE, [], 0),
            (PoleState.LIVE, ['P1'], 60),
        ]:
            with self.subTest(state=state, affected=affected, age=age):
                snap.state, t.affected_poles = state, affected
                snap.last_received = datetime.now(timezone.utc) - timedelta(minutes=age)
                with self.assertRaises(ValueError):
                    self.tickets.verify(t.ticket_id)

    def test_outage_cancellation_unmasks_dark_poles_in_both_layers(self):
        self.telemetry(1, energized=False)
        now = datetime.now(timezone.utc)
        payload = {'scope': 'dt', 'target_id': 'D1', 'start': now.isoformat(),
                   'end': (now + timedelta(minutes=5)).isoformat()}
        first = self.client.post('/api/sim/outage', json=payload).json()['outage_id']
        second = self.client.post('/api/sim/outage', json=payload).json()['outage_id']
        self.assertNotEqual(first, second)
        self.assertFalse(self.pipeline._get_dark_poles(now)[0])
        self.assertEqual(self.client.post(f'/api/outages/{first}/cancel').status_code, 200)
        self.assertFalse(self.pipeline._get_dark_poles(now)[0])
        self.assertEqual(self.client.post(f'/api/outages/{second}/cancel').status_code, 200)
        self.assertEqual(self.pipeline._get_dark_poles(now)[0], {'P1'})
        self.assertTrue(self.sim._is_pole_energized('P1', now))
        self.assertEqual([o['status'] for o in self.client.get('/api/outages').json()], ['cancelled'] * 2)
        self.assertEqual(self.client.post('/api/outages/missing/cancel').status_code, 404)

    def test_outage_expiry_and_validation(self):
        now = datetime.now(timezone.utc)
        start, end = now - timedelta(hours=2), now - timedelta(hours=1)
        outage = ScheduledOutage('old', 'dt', 'D1', start, end, 'maintenance')
        self.pipeline.add_scheduled_outage(outage)
        self.assertTrue(self.pipeline._is_in_scheduled_outage('P1', end + timedelta(minutes=44)))
        self.assertFalse(self.pipeline._is_in_scheduled_outage('P1', end + timedelta(minutes=45)))
        self.assertEqual(self.client.get('/api/outages').json()[0]['status'], 'expired')
        for pair in [(end, start), (start.replace(tzinfo=None), end)]:
            response = self.client.post('/api/sim/outage', json={'scope': 'dt', 'target_id': 'D1',
                                        'start': pair[0].isoformat(), 'end': pair[1].isoformat()})
            self.assertEqual(response.status_code, 400)

    def test_repair_never_replays_power_loss_or_restores_through_other_fault(self):
        self.telemetry(0, energized=False)
        t = self.ticket()
        now = datetime.now(timezone.utc)
        for fid in ('one', 'two'):
            fault = create_dt_fault(fid, 'D1', 'F1', now - timedelta(seconds=5))
            fault.affected_poles = {'P1'}
            self.sim.inject_fault(fault)
        first = self.client.post('/api/sim/repair', json={'fault_id': 'one'}).json()
        self.assertEqual(first['messages_generated'], 0)
        self.assertEqual(self.pipeline.snapshots['P1'].state, PoleState.DARK)
        second = self.client.post('/api/sim/repair', json={'fault_id': 'two'}).json()
        self.assertEqual(second['messages_generated'], 2)
        self.assertIn(t.ticket_id, second['closed_tickets'])
        self.assertTrue(all(t.status is TicketStatus.CLOSED for t in self.tickets.list_tickets()))
        self.assertEqual(self.pipeline.snapshots['P1'].last_event, 'power_restored')

    def test_scenario_heartbeats_follow_slice_time_and_fault_windows(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        fault = create_dt_fault('one', 'D1', 'F1', start + timedelta(minutes=4))
        fault.end_time = start + timedelta(minutes=13)
        with patch.object(self.sim.rng, 'randint', side_effect=lambda low, high: max(0, low)), patch.object(self.sim, 'add_noise', side_effect=lambda m, **_: m):
            messages = self.sim.run_scenario(start, 20, faults=[fault])
        self.assertEqual([m.true_wall_time for m in messages if m.event == EventType.HEARTBEAT.value],
                         [start, start + timedelta(minutes=15)])
        self.assertEqual([m.seq for m in messages], sorted(m.seq for m in messages))
        self.assertEqual(self.sim.current_time, start + timedelta(minutes=20))
