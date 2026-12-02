# Google Calendar en AgoraOne

Puedes conectar varias cuentas de Google en Windows, Linux y macOS. Cada una tiene su propio permiso. En macOS puedes seguir usando los calendarios y recordatorios del sistema.

## Preparar el cliente de Google

1. Crea un proyecto en Google Cloud con tu cuenta. Activa **Google Calendar API**. El nivel estándar permite empezar gratis, sin habilitar la facturación. [Nivel estándar de Google Workspace](https://developers.google.com/workspace/guides/quota-pricing)
2. En **Google Auth Platform**, configura la audiencia. Si el proyecto es solo para la cuenta que lo crea, usa **Personal**. Puedes crear un proyecto Personal para cada cuenta. Si usas **External › Testing**, añade las cuentas como usuarias de prueba. Google caduca esos permisos de Calendar a los siete días. En una organización que usa Google Workspace, el administrador puede restringir el acceso. [Audiencias de Google Auth Platform](https://support.google.com/cloud/answer/15549945)
3. En **Clientes**, crea un cliente OAuth del tipo **Aplicación de escritorio**. En **Acceso a los datos**, los permisos que usa AgoraOne son `calendar.calendarlist.readonly` para listar calendarios y `calendar.events` para consultar, crear y editar eventos. Ten a mano el ID del cliente y el secreto que te dé Google. [Guía de configuración de Google Calendar](https://developers.google.com/workspace/calendar/api/quickstart/python)

## Conectar y usar la cuenta

1. En **Ajustes › Agenda y avisos › Calendarios**, pulsa **Añadir cuenta de Google**. Ponle un nombre que puedas distinguir en el selector, como «Trabajo» o «Personal», y pega el ID y el secreto del cliente (si Google lo da).
2. Pulsa **Conectar con Google**. El navegador del sistema abre la página de Google. Elige la cuenta correcta, revisa los permisos y acepta. Cuando aparezca la respuesta del navegador, vuelve a AgoraOne.
3. Comprueba en Ajustes los calendarios de esa cuenta. Puedes ocultarlos, elegir un ámbito o marcarlos como **Solo en este equipo** o **Privado**. Los calendarios nuevos empiezan en **Normal**, como los de macOS. Watson, los avisos externos y las reglas de Llamadas solo pueden recibir datos de calendarios normales que estén visibles.
4. Abre **Agenda** para consultar los eventos. Al crear un evento elige el calendario de destino. Para cambiar uno existente, abre su detalle, revisa la ocurrencia y pulsa **Guardar los cambios**. Si cambió mientras lo estabas viendo, vuelve a abrir el detalle. AgoraOne nunca borra eventos.

El permiso para mantener la cuenta conectada y el secreto del cliente se guardan en el almacén de credenciales del sistema. Si Google rechaza el permiso, pulsa **Volver a conectar** en la fila de la cuenta y autoriza esa misma cuenta. Puedes volver a pegar el secreto del cliente si Google te lo dio.

**Olvidar cuenta** elimina ese permiso local y quita de la Agenda los calendarios de esa conexión. Los eventos siguen en Google. Para retirar también la autorización de Google, puedes hacerlo desde las conexiones de tu cuenta de Google. [Conexiones con terceros](https://myaccount.google.com/connections)

## Cuando una cuenta está en macOS y en Google

Una misma cuenta añadida a Calendario de macOS y conectada directamente en AgoraOne puede aparecer dos veces, también en los avisos. Ajustes y el selector indican si cada calendario viene de macOS o de Google Calendar. Si solo quieres verlo una vez, usa una fuente. Si mantienes ambas, aplica el ajuste de confidencialidad y de visibilidad en cada copia.

Los recordatorios solo están disponibles mediante macOS. Cuando usas únicamente Google Calendar, puedes consultar, crear y editar eventos.
