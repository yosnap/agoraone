# Llamadas (1.11, fases 1 y 2: conector, módulo y avisos)

Avisos y llamadas de voz al móvil del usuario. Decisión del usuario del 30/11/2026 (`AGENTS.md`). La fase 1 deja el
conector, el proceso de agentring y «Conectar con Hermes»; la fase 2 añade los avisos con reglas y las tarjetas de Watson.

## Qué hay

- **Contrato propio** (`core/agora_core/calls_transport.py`): `TransportStatus` y `Busy`. Lo demás del núcleo usa solo este
  contrato; únicamente `agentring_transport.py` y la tarjeta del conector conocen agentring.
- **Conector `agentring`** (tipo `web_api`, módulo `llamadas`): URL del relé y clave `ak_…` en el Llavero. «Probar» hace
  solo `GET /v1/status` con la clave como Bearer y enseña nombre del agente, si está en línea, número de móviles y versión;
  nunca la clave. `https` es obligatorio salvo en loopback o red privada (`WebApiSpec.private_http`).
- **Módulo `llamadas`**: apagado por defecto y no sigue a la conexión. Se enciende en Ajustes › Módulos (o en la tarjeta).
  Con el módulo apagado, las herramientas de Watson `avisar_por_telefono` y `llamarme` no se ofrecen y el worker de reglas está parado.
- **Proceso hijo** (`agentring_process.py`): con el módulo encendido y el conector configurado, el núcleo lanza
  `agentring mcp` sin shell, con la versión fijada (`v0.2.0`). La clave y la dirección van solo por entorno
  (`AGENTRING_API_KEY`, `AGENTRING_RELAY_URL`) y `AGENTRING_HOME` apunta a una carpeta propia en los datos de AgoraOne. Se
  para con SIGTERM al grupo de procesos y, si no cede, SIGKILL; el hijo recibe un entorno mínimo (PATH, HOME, idioma,
  temporales y lo suyo, nunca otras claves del núcleo) y su registro es privado (0600) y se recorta al arrancar. El PID se anota con su hora
  de inicio y su comando: los restos de una sesión anterior solo se paran al arrancar si coinciden y son `agentring mcp` (en Windows no se
  verifica y no se mata nada); se para al apagar el módulo o cerrar AgoraOne. Si falta agentring, la tarjeta da la orden de instalación
  (`agentring[voice]`); AgoraOne no lo instala.
- **Conectar con Hermes** (`agentring_hermes.py`, rutas en `routes_agentring.py`): `POST /agentring/hermes/preview` ejecuta
  `agentring connect hermes --dry-run --json --no-consult` y devuelve qué cambiaría con una huella; `POST
  /agentring/hermes/connect` exige `confirm: true` y la misma huella (409 si lo visto ya no vale), guarda copia de
  `config.yaml`, el archivo de entorno y `skills/agentring` en `profile-backups/agentring-hermes-<fecha>` y solo entonces
  ejecuta `agentring connect hermes --no-consult`. Con el módulo apagado ambas dan 409 (`/status` sigue respondiendo con `module_on`
  y la tarjeta desactiva el botón) y un segundo connect simultáneo también da 409. Nunca toca `~/.hermes/hermes-agent`.

## Garantías

- La clave solo vive en el Llavero y en el entorno del hijo; no sale en argumentos, registros ni respuestas (solo `hasKey`).
- Todas las rutas `/agentring/*` exigen la cookie de acceso.
- Lo que cuente agentring en la vista previa pasa por un filtro que oculta claves.
- Ninguna escritura en `~/.hermes` ocurre sin ver los cambios, confirmar y tener la copia previa.

## Pruebas

`core/tests/test_agentring.py`: relé falso en loopback (sondeo correcto, clave mala, la clave no aparece), ejecutable falso
para el proceso (arranca, no arranca con el módulo apagado, se para al apagarlo, restos de otra sesión, aviso de
instalación) y `connect hermes` con un `AGORA_HERMES_HOME` temporal (sin confirmar no escribe, la copia va antes,
siempre `--no-consult`, huella caducada). Nunca se ejecuta el agentring real ni se habla con un relé real.

## Avisos y llamadas (fase 2)

- **Contrato completo** (`calls_transport.py`): `send_message`, `call`, `Busy`, `NoDevices` y `TransportError`, más un
  `FakeTransport` que solo usan las pruebas. `agentring_transport.py` envía mensajes por REST (`POST /v1/messages`) y llama
  por MCP en un hilo aparte con un tiempo máximo largo (`agentring_mcp.py`). Solo hay una llamada a la vez: un `409 busy`
  se muestra como «Ya hay una llamada en curso.» y sin móviles registrados, como un aviso claro de que no hay dispositivos.
  Se guarda el `call_id` de la llamada.
- **Filtro de salida único** (`agentring_outbound.py`): solo sale texto de nivel normal; lo «solo en este Mac» y lo privado
  no llegan nunca al transporte. Se quitan las líneas con pinta de clave, el motivo (`reason`) se recorta a 500 caracteres
  y el texto a 4000. Lo omitido se registra sin el texto.
- **Reglas** (Ajustes › Llamadas, `routes_calls_settings.py`, `GET`/`PUT /calls/settings`, `src/settings/settings-llamadas.tsx`):
  reuniones que van a empezar, compromisos de hoy o mañana, encargos de Hermes que esperan confirmación y resumen del día
  (a la hora elegida). Todo apagado por defecto. Cada regla manda un mensaje o llama. Hay un tope al día (5 por defecto) y un
  horario de silencio (22:00 a 08:00 por defecto). Encender una regla cuenta como confirmar esos avisos.
- **Worker** (`calls_rules.py`, solo con el módulo `llamadas` encendido): evalúa las reglas, respeta tope y silencio y
  registra en `calls_log` (migración `0042_agentring_log.sql`) fecha, regla, tipo y estado, nunca el texto.
- **Watson** (`calls_tools.py`): `avisar_por_telefono` y `llamarme` solo dejan una propuesta. La tarjeta
  (`src/assistant/call-proposals.tsx`) enseña el texto exacto y los botones «Enviar al móvil» y «Llamarme ahora».
  Cada pulsación pide una vista previa (`POST /assistant/proposals/{id}/call-preview`) y confirma con un token de un solo uso
  (`POST /assistant/calls/confirm`); otro dueño o un token ya usado fallan. Un «sí» en el chat no envía nada.

Pruebas: `core/tests/test_calls_avisos.py` (filtro, privado, regla apagada, tope, silencio, `409 busy`, `no_devices`,
herramientas de Watson, confirmación con otro dueño o token usado, módulo apagado y ajustes por API) y la de render
`src/assistant/call-proposals.test.ts`.
