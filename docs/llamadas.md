# Llamadas (1.11, fase 1: conector y módulo)

Avisos y llamadas de voz al móvil del usuario. Decisión del usuario del 30/11/2026 (`AGENTS.md`). Esta fase deja el
conector, el proceso de agentring y «Conectar con Hermes»; los avisos con reglas y las tarjetas de Watson llegan en
las fases siguientes.

## Qué hay

- **Contrato propio** (`core/agora_core/calls_transport.py`): `TransportStatus` y `Busy`. Lo demás del núcleo usa solo este
  contrato; únicamente `agentring_transport.py` y la tarjeta del conector conocen agentring.
- **Conector `agentring`** (tipo `web_api`, módulo `llamadas`): URL del relé y clave `ak_…` en el Llavero. «Probar» hace
  solo `GET /v1/status` con la clave como Bearer y enseña nombre del agente, si está en línea, número de móviles y versión;
  nunca la clave. `https` es obligatorio salvo en loopback o red privada (`WebApiSpec.private_http`).
- **Módulo `llamadas`**: apagado por defecto y no sigue a la conexión. Se enciende en Ajustes › Módulos (o en la tarjeta).
  Sin herramientas de Watson en esta fase (`TOOLS["llamadas"]` vacío).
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
