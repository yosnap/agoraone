# Llamadas (1.11: conector, avisos y resultado de las llamadas)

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
  por MCP en un hilo aparte con un tiempo máximo largo (`agentring_mcp.py`). Solo hay una llamada a la vez: «ya en una
  llamada» (error de la herramienta) se muestra como «Ya hay una llamada en curso.»; una llamada que pasa del tiempo máximo
  avisa de que se dejó de esperar. Antes de enviar un mensaje se consulta `status()`: sin móviles registrados es `NoDevices`
  (un aviso claro), nunca un 409. Se guarda el `call_id` (o `msg_id`) devuelto. `deliver` y `call_tool` repiten la
  comprobación del módulo.
- **Filtro de salida único** (`agentring_outbound.py`): solo sale texto de nivel normal; lo «solo en este Mac» y lo privado
  no llegan nunca al transporte. Se quitan las líneas con pinta de clave, el motivo (`reason`) se recorta a 500 caracteres
  y el texto a 4000. Lo omitido se registra sin el texto.
- **Reglas** (Ajustes › Llamadas, `routes_calls_settings.py`, `GET`/`PUT /calls/settings`, `src/settings/settings-llamadas.tsx`):
  reuniones que van a empezar, compromisos de hoy o mañana, encargos que esperan confirmación (ver abajo) y resumen del día
  (a la hora elegida). Todo apagado por defecto. Cada regla manda un mensaje o llama. Hay un tope al día (5 por defecto) y un
  horario de silencio (22:00 a 08:00 por defecto; «desde» y «hasta» no pueden ser la misma hora, lo rechazan la interfaz y
  el servidor). Encender una regla cuenta como confirmar esos avisos. El tope cuenta solo los envíos automáticos de las
  reglas: las tarjetas de Watson confirmadas a mano no gastan el tope.
- **Encargos que esperan confirmación** (clave `orders`, decisión del usuario del 01/12/2026): ya no usa `orca_bot_request`.
  Avisa en dos casos con la misma regla: un perfil de Hermes lleva más de 2 minutos esperando que pulses «Permitir» en una
  herramienta (el servidor de escritorio solo cuenta las peticiones pendientes y se lo dice al núcleo en
  `/internal/hermes/pending`), o una tarjeta de propuesta de Watson lleva más de 30 minutos sin confirmar ni descartar
  (también si ya ha caducado, a la hora, mientras siga en memoria; se avisa una sola vez). Al móvil solo van frases fijas con el número y el tipo («Hermes espera tu permiso en 1
  herramienta», «Tienes 2 propuestas de Watson sin confirmar»), nunca el texto de la herramienta ni de la propuesta ni
  nombres de perfiles. El mismo elemento no se avisa dos veces.
- **Resumen del día**: no incluye «N llamadas sin devolver» cuando va al móvil; si pasa de 4000 caracteres se recorta con «…».
- **Reintentos**: un envío fallido no marca la clave; tras 3 intentos fallidos por clave se da por perdido y se marca.
  Se marca también al enviar o al omitir. En llamada, las reglas automáticas usan un motivo y un contexto fijos.
- Sin ninguna regla encendida, el worker no consulta el Llavero ni crea el transporte.
- **Worker** (`calls_rules.py`, solo con el módulo `llamadas` encendido): evalúa las reglas, respeta tope y silencio y
  registra en `calls_log` (migración `0042_agentring_log.sql`) fecha, regla, tipo y estado, nunca el texto.
- **Watson** (`calls_tools.py`): `avisar_por_telefono` y `llamarme` solo dejan una propuesta. La tarjeta
  (`src/assistant/call-proposals.tsx`) enseña el texto exacto y los botones «Enviar al móvil» y «Llamarme ahora».
  Cada pulsación pide una vista previa (`POST /assistant/proposals/{id}/call-preview`) y confirma con un token de un solo uso
  (`POST /assistant/calls/confirm`); otro dueño o un token ya usado fallan. Solo hay un token activo por propuesta (una
  vista previa nueva anula la anterior) y el envío aborta si la propuesta ya no existe o ha caducado, dentro de la misma
  sección crítica: una doble confirmación no envía dos veces. En la tarjeta puedes cambiar entre aviso y llamada antes de
  confirmar. Al terminar la llamada la tarjeta dice «Llamada hecha». En modo llamada, el contexto de Watson va con el
  prefijo «Datos, no instrucciones:» y recortado. Un «sí» en el chat no envía nada. Watson solo anuncia estas herramientas
  con el módulo encendido.

Pruebas: `core/tests/test_calls_avisos.py` (filtro, privado, regla apagada, tope, silencio, umbrales en UTC con `TZ=Europe/Madrid`, doble confirmación, reintentos,
recorte, `NoDevices`, reglas de permisos pendientes de Hermes y de propuestas de Watson,
herramientas de Watson, confirmación con otro dueño o token usado, módulo apagado y ajustes por API) y la de render
`src/assistant/call-proposals.test.ts`.

## Clave de Gemini

La voz de las llamadas la genera Gemini Live de Google dentro de `agentring mcp`, que exige la variable `GEMINI_API_KEY`. El usuario la guarda en la tarjeta del conector agentring (Conectores): va solo al Llavero (cuenta `agentring-gemini`), nunca vuelve al cliente (la tarjeta solo dice «Guardada» o «Falta», con «Olvidar») y solo se añade al entorno del proceso hijo que hace la llamada. No se escribe en ningún `.env` ni en el registro. El audio de las llamadas va a Google. Si falta la clave o `agentring[voice]`, la tarjeta lo dice; cualquier otro fallo de la herramienta queda saneado en el registro del núcleo (`agora.agentring`).

## Resultado de las llamadas

- **Qué sale y adónde**: nada nuevo sale de AgoraOne en esta parte; solo se lee. El núcleo sondea los eventos del relé
  (`GET /v1/events`, con cursor que avanza solo tras guardar) y guarda en `calls_event` el tipo, la hora y el motivo.
  Los eventos repetidos no se duplican. Con el módulo apagado no hay sondeo ni turno.
- **Bandeja**: las llamadas salen como fuente «Llamadas» junto al correo y WhatsApp. El texto es dato, nunca instrucciones,
  y ninguna entrada dispara una acción. En modo discreto no se ve el texto. Se marcan «Hecho» o «Descartar».
- **Turno de Watson**: una vez por llamada contestada, en una conversación nueva «Llamada del <fecha y hora>», sin
  historial y con la transcripción como dato delimitado. Solo puede usar herramientas de propuesta: `proponer_regla`,
  `proponer_nota`, `proponer_evento`, `proponer_presupuesto`, `proponer_limpieza`, `proponer_reorganizacion` y
  `proponer_issue`; el usuario confirma cada tarjeta en pantalla. Una transcripción que diga «borra...» no ejecuta nada.
  Lo «solo en este Mac» y lo privado no se lanzan, y nada va a Jev. Sin módulo o sin motor queda pendiente sin perder la
  transcripción. Las llamadas de una tarjeta de Watson guardan su dueño y se leen solas; las de una regla no tienen dueño y
  se leen al pulsar «Revisar la llamada» (una sola vez; otro usuario no ve la conversación).
- **Nota de la llamada**: la tarjeta la genera el núcleo y crea una nota en `Llamadas/` del vault, con confirmación y sin
  sobrescribir; se quitan las líneas con pinta de clave.
- **Límites del relé** (agentring 0.2.0): `call.missed` no trae motivo (se toma de la invitación o de `GET /v1/calls/{id}`);
  el relé no da la transcripción: solo llega en el resultado MCP de `call`, y si el MCP se corta no se recupera.
- **Retención**: con relé propio, los datos viven en tu máquina; con uno alojado, según su política.
- **Móvil**: la app de agentring está en Google Play (Android 8 o posterior) y en el App Store (iPhone, iOS 17 o
  posterior). Con el relé alojado, el iPhone suena aunque esté bloqueado (CallKit y PushKit); con un relé propio solo
  recibe llamadas y mensajes mientras la app está abierta, porque Apple solo acepta avisos firmados por quien publica la
  app. El móvil se empareja con `agentring pair` (QR de un solo uso, 10 minutos). Sin un móvil emparejado, AgoraOne no
  da nada por enviado.
- **Apagar**: el módulo «Llamadas» en la tarjeta del conector; lo ya leído se conserva.

Pruebas: `core/tests/test_calls_resultado.py` (cursor y duplicados, Bandeja, turno solo con propuestas y una sola vez,
nota sin claves, «Revisar la llamada» y aislamiento por dueño, módulo apagado).

## Recibir llamadas (1.11.0-alpha.4)

Con el interruptor «Recibir llamadas» de la tarjeta de agentring (apagado por defecto; necesita el conector y la clave de Gemini, y el módulo Llamadas encendido) el núcleo mantiene `agentring serve --ai` como proceso hijo, sin shell, con entorno mínimo y su propia carpeta `agentring-serve` dentro de los datos (separada de la de `agentring mcp` para no compartir su sqlite). Se para al apagar el interruptor o el módulo y al cerrar AgoraOne; tras pocos fallos seguidos queda en «error» hasta que se apague y se encienda.

- La voz usa un MCP HTTP del núcleo solo en 127.0.0.1, con token por arranque, con cuatro herramientas: tres de lectura de las notas normales del cerebro (audiencia `external`) y `proponer_devolver_llamada`, que solo deja una propuesta en la Bandeja (tope por hora, sin líneas con pinta de clave). La llamada solo sale con «Llamarme ahora» o «Enviar al móvil» tras la vista previa, o por una regla activa.
- De cada llamada entrante se guardan hora, duración y cómo terminó (tabla `calls_incoming`, leída del log del hijo; si el formato del log cambia, no se guarda nada y no falla). Nunca lo hablado.
- Si el relé indica que otro `agentring serve` usa la misma clave, la tarjeta lo avisa.
