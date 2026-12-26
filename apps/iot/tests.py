import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import User, UserRole
from apps.iot.models import Gate, GateCommand, MqttConnectionLease
from apps.iot.services.mqtt import MqttError, command_payload, execute_mqtt_command


MQTT_TEST = dict(MQTT_HOST='localhost', MQTT_USERNAME='test', MQTT_PASSWORD='test',
                 MQTT_CLIENT_ID='foresta-tests', MQTT_TOPIC_PREFIX='nodotech/v1',
                 MQTT_TLS=False, MQTT_CONNECT_TIMEOUT=1, MQTT_ACK_TIMEOUT=8, MQTT_PULSE_COOLDOWN=5)


@override_settings(**MQTT_TEST)
class GateApiTests(APITestCase):
    def setUp(self):
        self.gate = Gate.objects.create(name='Acceso', gateway_uid='GW-1', node_uid='NODE-1', component_uid='RELAY-1')
        self.user = User.objects.create_user(email='operator@example.com', password='test', role=UserRole.OPERADOR)
        self.client.force_authenticate(self.user)
        self.url = f'/api/v1/iot/components/{self.gate.pk}/pulse/'

    def role(self, role):
        self.user.role = role
        self.user.save()
        self.client.force_authenticate(self.user)

    def test_anonymous_denied(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/v1/iot/components/').status_code, 401)
        self.assertEqual(self.client.post(self.url, {}).status_code, 401)

    @override_settings(MQTT_PASSWORD='')
    def test_catalogue_does_not_require_broker_or_nodotech(self):
        self.role(UserRole.CONSULTA)
        response = self.client.get('/api/v1/iot/components/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['components'][0]['name'], 'Acceso')
        self.assertNotIn('password', str(response.data).lower())

    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_readonly_cannot_operate(self, exchange):
        self.role(UserRole.CONSULTA)
        self.assertEqual(self.client.post(self.url, {}).status_code, 403)
        exchange.assert_not_called()

    def test_only_admin_can_configure(self):
        data = dict(name='Nuevo', gateway_uid='GW-2', node_uid='N', component_uid='R')
        self.assertEqual(self.client.post('/api/v1/iot/components/', data).status_code, 403)
        self.assertEqual(self.client.patch(f'/api/v1/iot/components/{self.gate.pk}/', {'name': 'x'}).status_code, 403)
        self.role(UserRole.ADMINISTRADOR)
        self.assertEqual(self.client.post('/api/v1/iot/components/', data).status_code, 201)
        self.assertEqual(self.client.patch(f'/api/v1/iot/components/{self.gate.pk}/', {'name': 'Editado'}).status_code, 200)
        self.gate.refresh_from_db()
        self.assertEqual(self.gate.name, 'Editado')

    def test_admin_rejects_duplicate_or_topic_injection(self):
        self.role(UserRole.ADMINISTRADOR)
        data = dict(name='Nuevo', gateway_uid='GW-1', node_uid='NODE-1', component_uid='RELAY-1')
        self.assertEqual(self.client.post('/api/v1/iot/components/', data).status_code, 400)
        for uid in ['GW/command', '+', '#', 'GW 1']:
            data['gateway_uid'] = uid
            self.assertEqual(self.client.post('/api/v1/iot/components/', data).status_code, 400)

    @patch('apps.iot.services.mqtt.execute_mqtt_command', return_value={'success': True})
    def test_confirmed_pulse_audited_and_default_duration_used(self, exchange):
        self.gate.pulse_ms = 900
        self.gate.save()
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 201)
        command = GateCommand.objects.get()
        self.assertEqual(command.pulse_ms, 900)
        self.assertEqual(command.status, 'executed')
        self.assertEqual(command.requested_by, self.user)
        self.assertEqual(command.target['gateway_uid'], 'GW-1')
        self.gate.refresh_from_db()
        self.assertIsNotNone(self.gate.last_confirmed_at)
        self.assertIsNone(MqttConnectionLease.objects.get().owner)
        exchange.assert_called_once()
        self.assertEqual(self.client.get('/api/v1/iot/components/').data['components'][0]['status'], 'UNKNOWN')

    @patch('apps.iot.services.mqtt.execute_mqtt_command', return_value={'success': True})
    def test_no_trailing_slash_and_existing_api_alias(self, exchange):
        self.assertEqual(self.client.post(self.url.replace('/api/v1/', '/api/').rstrip('/'), {'pulse_ms': 500}).status_code, 201)
        self.assertEqual(GateCommand.objects.get().pulse_ms, 500)

    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_unknown_disabled_and_invalid_duration_do_not_publish(self, exchange):
        self.assertEqual(self.client.post('/api/v1/iot/components/99999/pulse/', {}).status_code, 404)
        for value in [0, 49, 3001, 'bad']:
            self.assertEqual(self.client.post(self.url, {'pulse_ms': value}).status_code, 400)
        self.gate.enabled = False
        self.gate.save()
        self.assertEqual(self.client.post(self.url, {}).status_code, 404)
        exchange.assert_not_called()

    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_on_off_never_actuate(self, exchange):
        for action in ['on', 'off']:
            self.assertEqual(self.client.post(self.url.replace('pulse', action), {}).status_code, 405)
        exchange.assert_not_called()

    @override_settings(MQTT_PASSWORD='')
    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_missing_configuration_returns_503_without_command(self, exchange):
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['code'], 'MQTT_CONFIGURATION_ERROR')
        self.assertEqual(GateCommand.objects.count(), 0)
        exchange.assert_not_called()

    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_timeout_is_not_success_and_not_retried(self, exchange):
        exchange.side_effect = MqttError('Sin confirmación', 'MQTT_ACK_TIMEOUT', 504)
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 504)
        self.assertEqual(GateCommand.objects.get().status, 'timeout')
        self.gate.refresh_from_db()
        self.assertIsNone(self.gate.last_confirmed_at)
        self.assertGreater(self.gate.next_command_at, timezone.now())
        self.assertIsNone(MqttConnectionLease.objects.get().owner)
        exchange.assert_called_once()

    @patch('apps.iot.services.mqtt.execute_mqtt_command')
    def test_rejection_and_unexpected_errors_audited_and_lease_released(self, exchange):
        for exc, expected_status, expected_http in [
            (MqttError('Rechazado', 'MQTT_COMMAND_REJECTED', 409), 'rejected', 409),
            (OSError('private connection info'), 'failed', 503),
        ]:
            Gate.objects.filter(pk=self.gate.pk).update(next_command_at=None)
            exchange.side_effect = exc
            response = self.client.post(self.url, {})
            self.assertEqual(response.status_code, expected_http)
            self.assertEqual(GateCommand.objects.first().status, expected_status)
            self.assertNotIn('private connection info', str(response.data))
            self.assertIsNone(MqttConnectionLease.objects.get().owner)

    @patch('apps.iot.services.mqtt.execute_mqtt_command', return_value={'success': True})
    def test_cooldown_and_global_connection_lease(self, exchange):
        self.assertEqual(self.client.post(self.url, {}).status_code, 201)
        self.assertEqual(self.client.post(self.url, {}).status_code, 409)
        exchange.assert_called_once()
        Gate.objects.filter(pk=self.gate.pk).update(next_command_at=None)
        MqttConnectionLease.objects.update(owner=uuid.uuid4(), expires_at=timezone.now() + timedelta(seconds=30))
        response = self.client.post(self.url, {})
        self.assertEqual(response.data['code'], 'MQTT_BUSY')
        self.assertEqual(GateCommand.objects.count(), 1)

    @patch('apps.iot.services.mqtt.execute_mqtt_command', return_value={'success': True})
    def test_expired_lease_recovers(self, exchange):
        MqttConnectionLease.objects.create(key='foresta-tests', owner=uuid.uuid4(), expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.post(self.url, {}).status_code, 201)

    def test_history_is_limited_to_requested_gate(self):
        other = Gate.objects.create(name='Otro', gateway_uid='GW-2', node_uid='N', component_uid='R')
        for i in range(25):
            GateCommand.objects.create(gate=self.gate, requested_by=self.user, pulse_ms=700)
        GateCommand.objects.create(gate=other, requested_by=self.user, pulse_ms=700)
        data = self.client.get(self.url.replace('pulse/', 'commands/')).data
        self.assertEqual(len(data), 20)
        self.assertTrue(all(item['gate'] == self.gate.pk for item in data))


class FakeMqttClient:
    messages = []
    subscription_fails = False
    connection_fails = False
    publish_fails = False
    disconnected = False

    def __init__(self, *args, **kwargs):
        self.step = 0
        self.publications = []
        self.messages = list(type(self).messages)

    def username_pw_set(self, *args): pass
    def tls_set(self, **kwargs): pass
    def connect(self, *args, **kwargs): pass

    def subscribe(self, topic, qos):
        self.ack_topic = topic
        return (0, 1)

    def publish(self, topic, payload, qos, retain):
        self.publications.append((topic, json.loads(payload), qos, retain))
        return SimpleNamespace(rc=1 if self.publish_fails else 0)

    def loop(self, timeout):
        if self.step == 0:
            self.on_connect(self, None, None, SimpleNamespace(is_failure=self.connection_fails), None)
        elif self.step == 1:
            self.on_subscribe(self, None, 1, [SimpleNamespace(is_failure=self.subscription_fails)], None)
        elif self.messages:
            self.on_message(self, None, self.messages.pop(0))
        self.step += 1
        return 0

    def disconnect(self):
        self.disconnected = True


@override_settings(**{**MQTT_TEST, 'MQTT_ACK_TIMEOUT': 0.01})
class MqttProtocolTests(SimpleTestCase):
    def setUp(self):
        self.command = SimpleNamespace(pk=5, command_id=uuid.uuid4(), pulse_ms=700,
                                       target={'gateway_uid': 'GW-1', 'node_uid': 'NODE-1', 'component_uid': 'RELAY-1'})
        self.client = FakeMqttClient()
        self.patcher = patch('paho.mqtt.client.Client', return_value=self.client)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def message(self, **changes):
        data = {**self.command.target, 'command_id': str(self.command.command_id), 'command_pk': '5',
                'stage': 'executed', 'success': True}
        data.update(changes)
        return SimpleNamespace(topic='nodotech/v1/GW-1/command/ack', retain=False, payload=json.dumps(data).encode())

    def test_waits_for_subscription_and_publishes_once_without_retain(self):
        self.client.messages = [self.message()]
        execute_mqtt_command(self.command)
        self.assertEqual(len(self.client.publications), 1)
        topic, data, qos, retain = self.client.publications[0]
        self.assertEqual(topic, 'nodotech/v1/GW-1/command')
        self.assertEqual(data['command'], 'PULSE_RELAY')
        self.assertEqual(data['component_uid'], 'RELAY-1')
        self.assertEqual(qos, 1)
        self.assertFalse(retain)
        self.assertTrue(self.client.disconnected)

    def test_ignores_received_stage_other_commands_targets_and_retained_ack(self):
        retained = self.message()
        retained.retain = True
        bad = SimpleNamespace(topic='nodotech/v1/GW-1/command/ack', retain=False, payload=b'not-json')
        self.client.messages = [
            self.message(stage='received'), self.message(command_id=str(uuid.uuid4())),
            self.message(gateway_uid='GW-2'), self.message(node_uid='other'),
            self.message(component_uid='other'), self.message(command_pk='99'),
            self.message(success='true'), retained, bad, self.message(),
        ]
        self.assertTrue(execute_mqtt_command(self.command)['success'])
        self.assertFalse(self.client.messages)

    def test_only_received_stage_times_out(self):
        self.client.messages = [self.message(stage='received')]
        with self.assertRaises(MqttError) as caught:
            execute_mqtt_command(self.command)
        self.assertEqual(caught.exception.code, 'MQTT_ACK_TIMEOUT')
        self.assertEqual(len(self.client.publications), 1)
        self.assertTrue(self.client.disconnected)

    def test_explicit_rejection(self):
        self.client.messages = [self.message(success=False)]
        with self.assertRaises(MqttError) as caught:
            execute_mqtt_command(self.command)
        self.assertEqual(caught.exception.code, 'MQTT_COMMAND_REJECTED')

    def test_failed_subscription_never_publishes(self):
        self.client.subscription_fails = True
        with self.assertRaises(MqttError):
            execute_mqtt_command(self.command)
        self.assertEqual(self.client.publications, [])

    def test_rejected_connection_never_publishes(self):
        self.client.connection_fails = True
        with self.assertRaises(MqttError):
            execute_mqtt_command(self.command)
        self.assertEqual(self.client.publications, [])

    @override_settings(MQTT_ACK_TIMEOUT=8)
    def test_expiry_envelope_compatible_with_updated_firmware(self):
        payload = command_payload(self.command)
        self.assertEqual(payload['expires_at_epoch']-payload['issued_at_epoch'], 8)
        self.assertEqual(payload['command_pk'], '5')
        self.assertEqual(payload['correlation_id'], str(self.command.command_id))
