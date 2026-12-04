# Google Calendar en AgoraOne

Puedes conectar varias cuentas de Google en Windows, Linux y macOS. Cada una tiene su propio permiso. En macOS puedes seguir usando los calendarios y recordatorios del sistema.

## Preparar el cliente de Google

1. Crea o selecciona un proyecto en Google Cloud. En **APIs y servicios › Biblioteca**, busca **Google Calendar API** y pulsa **Habilitar**. El nivel estándar permite empezar gratis, sin habilitar la facturación. [Guía de Google Calendar](https://developers.google.com/workspace/calendar/api/quickstart/python) · [Nivel estándar de Google Workspace](https://developers.google.com/workspace/guides/quota-pricing)
2. En **Google Auth Platform › Público**, elige el tipo **Externo**. Si solo vas a conectar la cuenta que crea el proyecto, Google también ofrece el tipo **Personal**, limitado a esa cuenta. [Tipos de público de Google Auth Platform](https://support.google.com/cloud/answer/15549945?hl=es)
3. En **Clientes › Crear cliente**, elige **App de escritorio**. AgoraOne prepara la URI de redirección local automáticamente, así que puedes guardar el cliente sin rellenar ninguna URI. Si Google devuelve `redirect_uri_mismatch`, revisa el tipo de cliente. Ese error aparece al usar un cliente de tipo **Aplicación web** con este flujo. Ten a mano el ID del cliente y el secreto que te dé Google. [OAuth de escritorio en Google](https://developers.google.com/identity/protocols/oauth2/native-app?hl=es)
4. En **Acceso a los datos**, los permisos que usa AgoraOne son `calendar.calendarlist.readonly` para listar calendarios y `calendar.events` para consultar, crear y editar eventos.

### Autorizar cuentas externas

- En estado **Prueba**, añade en **Público › Usuarios de prueba** cada cuenta que quieras conectar. Si falta una cuenta en esa lista, Google muestra «Acceso bloqueado» y el error **403: access_denied**. El permiso caduca a los siete días. Cuando ocurra, pulsa **Volver a conectar** en AgoraOne y autoriza de nuevo esa cuenta. En Google Workspace, el administrador puede restringir el acceso. [Estado y usuarios de prueba](https://support.google.com/cloud/answer/15549945?hl=es)
- Si Google muestra el aviso de **app no verificada** y reconoces el cliente OAuth que creaste, abre **Configuración avanzada › Ir a …** para llegar a la pantalla de consentimiento. En estado **Prueba**, la cuenta debe seguir en **Usuarios de prueba**. [Aviso de app no verificada](https://support.google.com/cloud/answer/7454865?hl=es)

### Pasar a Producción

1. Si **Público › Publicar app** está deshabilitado, completa **Información de la marca** con el nombre de la app, el correo de asistencia y URL válidas para la página principal y la política de privacidad. Añade el dominio de esas URL a **Dominios autorizados** y guarda. Puedes dejar el logotipo vacío. [Información de la marca en Google Auth Platform](https://support.google.com/cloud/answer/15549049?hl=es)
2. Vuelve a **Público** y pulsa **Publicar app**. Para conectar tus propias cuentas puedes usar el cliente en **Producción** sin solicitar la verificación si Google permite continuar. En ese caso sigue apareciendo el aviso de app no verificada y se mantiene el límite de **100 usuarios nuevos en total** para el proyecto. Las autorizaciones concedidas en **Producción** quedan fuera de la caducidad de siete días de **Prueba**. Si AgoraOne ya te pide **Volver a conectar**, autoriza la cuenta de nuevo con la app en Producción. [Estado de publicación y límite de usuarios](https://support.google.com/cloud/answer/15549945?hl=es)

## Conectar y usar la cuenta

1. En **Ajustes › Agenda y avisos › Calendarios**, pulsa **Añadir cuenta de Google**. Ponle un nombre que puedas distinguir en el selector, como «Trabajo» o «Personal», y pega el ID y el secreto del cliente (si Google lo da). Con el tipo **Externo** puedes usar el mismo ID y secreto para varias cuentas. Conecta y autoriza cada una por separado.
2. Pulsa **Conectar con Google**. El navegador del sistema abre la página de Google. Elige la cuenta correcta, revisa los permisos y acepta. Cuando aparezca la respuesta del navegador, vuelve a AgoraOne.
3. Comprueba en Ajustes los calendarios de esa cuenta. Puedes ocultarlos, elegir un ámbito o marcarlos como **Solo en este equipo** o **Privado**. Los calendarios nuevos empiezan en **Normal**, como los de macOS. Watson, los avisos externos y las reglas de Llamadas solo pueden recibir datos de calendarios normales que estén visibles.
4. Abre **Agenda** para consultar los eventos. Al crear un evento elige el calendario de destino. Para cambiar uno existente, abre su detalle, revisa la ocurrencia y pulsa **Guardar los cambios**. Si tiene invitados, verás antes de guardar que el calendario les avisará del cambio. Si el evento cambió mientras lo estabas viendo, vuelve a abrir el detalle. AgoraOne nunca borra eventos.

El permiso para mantener la cuenta conectada y el secreto del cliente se guardan en el almacén de credenciales del sistema. Si Google rechaza el permiso, el aviso de la Agenda te lleva a los ajustes de calendarios. Pulsa **Volver a conectar** en la fila de la cuenta y autoriza esa misma cuenta. Puedes volver a pegar el secreto del cliente si Google te lo dio.

**Olvidar cuenta** elimina ese permiso local y quita de la Agenda los calendarios de esa conexión. Los eventos siguen en Google. Para retirar también la autorización de Google, puedes hacerlo desde las conexiones de tu cuenta de Google. [Conexiones con terceros](https://myaccount.google.com/connections)

## Notificaciones de los eventos

Los avisos que aparecen en los eventos de Google Calendar, como una notificación 30 minutos antes, siguen la configuración de Google. Para cambiar el aviso predeterminado, abre **Google Calendar › Configuración › Configuración de mis calendarios**, elige el calendario y busca **Notificaciones de eventos**. También puedes personalizarlas en un evento concreto. Los avisos de AgoraOne tienen su propia configuración en **Ajustes › Agenda y avisos**. [Notificaciones de Google Calendar](https://support.google.com/calendar/answer/37242?co=GENIE.Platform%3DDesktop&hl=es) · [Avisos de AgoraOne](agenda-avisos.md)

## Cuando una cuenta está en macOS y en Google

Una misma cuenta añadida a Calendario de macOS y conectada directamente en AgoraOne puede aparecer dos veces, también en los avisos. Ajustes y el selector indican si cada calendario viene de macOS o de Google Calendar. Si solo quieres verlo una vez, usa una fuente. Si mantienes ambas, aplica el ajuste de confidencialidad y de visibilidad en cada copia.

Los recordatorios solo están disponibles mediante macOS. Cuando usas únicamente Google Calendar, puedes consultar, crear y editar eventos.
