"""Bounded MQTT exchange per pulse; no background worker or Nodotech API required."""
import json
import logging
import re
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from apps.iot.models import Gate, GateCommand, MqttConnectionLease

logger = logging.getLogger(__name__)


class MqttError(Exception):
    def __init__(self, detail, code='MQTT_CONNECTION_ERROR', status=503):
        super().__init__(detail)
        self.detail, self.code, self.status = detail, code, status


def check_configuration():
    if not all([settings.MQTT_HOST, settings.MQTT_CLIENT_ID, settings.MQTT_USERNAME, settings.MQTT_PASSWORD]):
        raise MqttError('Configura la conexión MQTT del backend.', 'MQTT_CONFIGURATION_ERROR')
    if not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', settings.MQTT_TOPIC_PREFIX):
        raise MqttError('El prefijo MQTT no es válido.', 'MQTT_CONFIGURATION_ERROR')


def command_payload(command):
    now = timezone.now()
    return {
        'v': 1, 'type': 'gateway_command', **command.target,
        'command_pk': str(command.pk), 'command_id': str(command.command_id),
        'correlation_id': str(command.command_id), 'command': 'PULSE_RELAY',
        'command_type': 'RELAY_PULSE', 'pulse_ms': command.pulse_ms,
        'issued_at_epoch': int(now.timestamp()),
        'expires_at_epoch': int(now.timestamp()) + settings.MQTT_ACK_TIMEOUT,
        'expires_at': (now + timedelta(seconds=settings.MQTT_ACK_TIMEOUT)).isoformat(),
    }


def execute_mqtt_command(command):
    """Wait for SUBACK before publishing. Never retry an uncertain pulse."""
    import paho.mqtt.client as mqtt

    target = command.target
    base = f'{settings.MQTT_TOPIC_PREFIX}/{target["gateway_uid"]}'
    ack_topic = f'{base}/command/ack'
    subscribed = False
    failure = None
    ack = None

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=settings.MQTT_CLIENT_ID,
                         clean_session=True, reconnect_on_failure=False)
    client.connect_timeout = settings.MQTT_CONNECT_TIMEOUT
    client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)
    if settings.MQTT_TLS:
        client.tls_set(ca_certs=settings.MQTT_CA_CERTS or None)

    def on_connect(client, userdata, flags, reason_code, properties):
        nonlocal failure
        if reason_code.is_failure:
            failure = MqttError('El broker rechazó la conexión MQTT.')
        elif client.subscribe(ack_topic, qos=1)[0] != mqtt.MQTT_ERR_SUCCESS:
            failure = MqttError('No se pudo suscribir a las confirmaciones MQTT.')

    def on_subscribe(client, userdata, mid, reason_codes, properties):
        nonlocal subscribed, failure
        if not reason_codes or any(code.is_failure for code in reason_codes):
            failure = MqttError('El broker no permite recibir las confirmaciones del portón.')
        else:
            subscribed = True

    def on_message(client, userdata, message):
        nonlocal ack
        if message.topic != ack_topic or message.retain:
            return
        try:
            data = json.loads(message.payload)
        except (ValueError, UnicodeError):
            return
        if not isinstance(data, dict):
            return
        expected = {**target, 'command_id': str(command.command_id), 'command_pk': str(command.pk)}
        if any(str(data.get(key, '')) != str(value) for key, value in expected.items()):
            return
        if data.get('stage') == 'executed' and type(data.get('success')) is bool:
            ack = data

    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message

    def pump_until(predicate, timeout):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            result = client.loop(timeout=min(0.2, max(0.01, deadline - time.monotonic())))
            if failure:
                raise failure
            if result != mqtt.MQTT_ERR_SUCCESS:
                raise MqttError('Se perdió la conexión MQTT. Verifica el portón antes de repetir.', status=502)
        return predicate()

    try:
        client.connect(settings.MQTT_HOST, settings.MQTT_PORT, keepalive=30)
        if not pump_until(lambda: subscribed, settings.MQTT_CONNECT_TIMEOUT):
            raise MqttError('No se pudo iniciar la comunicación MQTT.')
        info = client.publish(f'{base}/command', json.dumps(command_payload(command)), qos=1, retain=False)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise MqttError('No se pudo enviar el pulso MQTT.', status=502)
        if not pump_until(lambda: ack is not None, settings.MQTT_ACK_TIMEOUT):
            raise MqttError('Sin confirmación del equipo. El pulso pudo ejecutarse; verifica el portón antes de repetir.',
                            'MQTT_ACK_TIMEOUT', 504)
        if not ack['success']:
            raise MqttError('El equipo rechazó el pulso. Revisa su configuración o espera antes de repetir.',
                            'MQTT_COMMAND_REJECTED', 409)
        return ack
    finally:
        client.disconnect()


def pulse_gate(gate, user, pulse_ms):
    check_configuration()
    now = timezone.now()
    lease_key = settings.MQTT_CLIENT_ID
    MqttConnectionLease.objects.get_or_create(key=lease_key)
    owner = uuid.uuid4()
    expires = now + timedelta(seconds=2 * settings.MQTT_CONNECT_TIMEOUT + settings.MQTT_ACK_TIMEOUT + 15)
    acquired = MqttConnectionLease.objects.filter(key=lease_key).filter(
        Q(expires_at__isnull=True) | Q(expires_at__lte=now)
    ).update(owner=owner, expires_at=expires)
    if not acquired:
        raise MqttError('Hay otra orden en curso. Espera unos segundos.', 'MQTT_BUSY', 409)
    try:
        updated = Gate.objects.filter(pk=gate.pk, enabled=True).filter(
            Q(next_command_at__isnull=True) | Q(next_command_at__lte=now)
        ).update(next_command_at=expires)
        if not updated:
            raise MqttError('Portón deshabilitado o en pausa entre pulsos.', 'GATE_BUSY', 409)
        command = GateCommand.objects.create(
            gate=gate, requested_by=user, pulse_ms=pulse_ms,
            target={key: getattr(gate, key) for key in ('gateway_uid', 'node_uid', 'component_uid')},
        )
        try:
            execute_mqtt_command(command)
        except MqttError as exc:
            command.status = {'MQTT_ACK_TIMEOUT': 'timeout', 'MQTT_COMMAND_REJECTED': 'rejected'}.get(exc.code, 'failed')
            command.detail = exc.detail
            command.save(update_fields=['status', 'detail', 'updated_at'])
            raise
        except Exception as exc:
            logger.warning('MQTT exchange failed (%s), command=%s', type(exc).__name__, command.command_id)
            command.status, command.detail = 'failed', 'Error de comunicación MQTT; verifica el portón antes de repetir.'
            command.save(update_fields=['status', 'detail', 'updated_at'])
            raise MqttError(command.detail) from exc
        else:
            command.status = 'executed'
            command.detail = 'Pulso ejecutado y confirmado por el equipo.'
            command.save(update_fields=['status', 'detail', 'updated_at'])
            Gate.objects.filter(pk=gate.pk).update(last_confirmed_at=timezone.now())
            return command
        finally:
            Gate.objects.filter(pk=gate.pk).update(next_command_at=timezone.now() + timedelta(seconds=settings.MQTT_PULSE_COOLDOWN))
    finally:
        MqttConnectionLease.objects.filter(key=lease_key, owner=owner).update(owner=None, expires_at=None)
