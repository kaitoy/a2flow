---
title: Usuarios, grupos y tenants
sidebar_position: 2
---

# Usuarios, grupos y tenants

Tres secciones de administración determinan quién puede iniciar sesión y a qué pertenece: las cuentas individuales, los conjuntos con nombre que conceden roles en bloque y el tenant en el que se encuentran todos ellos.

![Diagrama de flujo que muestra un tenant que contiene usuarios y grupos de usuarios, la pertenencia que vincula a un usuario con su grupo, y cómo tanto los roles propios del usuario como los de sus grupos conforman sus roles efectivos.](./img/users-groups-relationship.svg#gh-light-mode-only)
![Diagrama de flujo que muestra un tenant que contiene usuarios y grupos de usuarios, la pertenencia que vincula a un usuario con su grupo, y cómo tanto los roles propios del usuario como los de sus grupos conforman sus roles efectivos.](./img/users-groups-relationship-dark.svg#gh-dark-mode-only)

Un usuario pertenece como máximo a un tenant y a cualquier número de grupos de ese tenant. Toda comprobación de autorización usa la **unión** de los roles concedidos a la cuenta y los heredados de sus grupos; consulta [Roles y autorización](../concepts/authorization.md).

## Usuarios {#users}

Abre **Usuarios** en la barra lateral de administración para gestionar las cuentas. La lista muestra una fila por cuenta; al hacer clic en un nombre de usuario se abre su página de detalle, donde puedes editar los mismos campos o eliminar la cuenta.

| Campo | Notas |
|---|---|
| **Nombre de usuario** | Único dentro del tenant. No se puede editar después de crearlo. |
| **Nombre** / **Apellidos** | Se muestran juntos como nombre visible en todos los lugares donde se nombra a un usuario. |
| **Correo electrónico** | La dirección a la que se envía el correo de notificación. |
| **Contraseña** | Nunca se vuelve a mostrar. Al editar, si la dejas en blanco se conserva la contraseña actual. Si estableces una nueva, se cierra la sesión del usuario en todos los lugares donde la tenga iniciada. Una contraseña que estableces para otra persona, al crear o al editar, debe cambiarla ese usuario en su próximo inicio de sesión; consulta [Una contraseña establecida por un administrador](#password-set-by-an-admin). |
| **Cuenta de servicio** | Solo se establece al crear. Una cuenta que no puede iniciar sesión y solo actúa mediante [Personal Access Tokens (PAT)](./personal-access-tokens.md#service-accounts), así que no tiene **Contraseña** ni autenticación en dos pasos. |
| **Habilitado** | Desmárcalo para impedir el inicio de sesión sin eliminar la cuenta. En la lista, una cuenta deshabilitada aparece atenuada y lleva una pequeña insignia en el avatar, así que la propia columna **Habilitado** se puede ocultar desde el selector de columnas. |
| **Correo verificado** | Las direcciones sin verificar quedan excluidas de la [entrega de correo](./notifications.md#email-delivery). Consulta [Verificación del correo](#email-verification). |
| **Roles** | Una casilla por rol; consulta más abajo. |
| **Grupos** | Las pertenencias, editables desde cualquiera de los dos lados. |

Una cuenta que ha iniciado sesión mediante [inicio de sesión único](./single-sign-on.md) lleva la insignia **SSO** en la lista y en su página de detalle. Las cuentas creadas así no tienen contraseña hasta que un administrador establece una, que el usuario debe cambiar en su próximo inicio de sesión.

### Roles {#roles}

El formulario de creación y la página de detalle incluyen un selector de roles, con una casilla por rol, y la lista muestra una columna **Roles**.

- **Superadministrador** solo se ofrece a un Superadministrador que haya iniciado sesión. En cualquier otro caso, concederlo o revocarlo se rechaza.
- Superadministrador es mutuamente excluyente con todos los demás roles, así que al marcarlo se deshabilitan los demás (y viceversa), con una indicación que explica por qué.
- La columna Roles no se puede ordenar ni filtrar, porque los roles se guardan como una lista y no como un único valor.

**Roles de los grupos.** El selector edita solo las concesiones **directas**. Los roles heredados de un [grupo de usuarios](./users-and-groups.md#user-groups) aparecen debajo, en **Roles de los grupos**, como chips de solo lectura: solo se pueden cambiar editando el grupo. La columna Roles de la lista muestra ambos, con los heredados atenuados, de modo que queda claro qué concesiones se pueden cambiar desde esta página.

### Grupos {#groups}

Las pertenencias actuales se muestran como chips que se pueden quitar; **Seleccionar grupos…** abre una tabla paginada y filtrable con los grupos del tenant para añadir más. El botón está oculto para una cuenta de ámbito de plataforma (un Superadministrador o el usuario del sistema creado inicialmente), que no pertenece a ningún tenant y, por tanto, nunca puede ser miembro. La misma pertenencia se puede editar desde el lado del [grupo](./users-and-groups.md#user-groups).

### Suplantar {#impersonate}

Las filas de los usuarios a los que puedes suplantar incluyen la acción **Suplantar**. Está oculta en tu propia fila, en la de cualquier Superadministrador y, salvo que seas Superadministrador, en la de cualquier Administrador. Al confirmar, llegas a la página de bienvenida actuando como ese usuario. Consulta [Suplantación](../concepts/impersonation.md) para ver las reglas completas y cómo dejar de hacerlo.

### Verificación del correo {#email-verification}

Cuando registras a un usuario o cambias su **Correo electrónico**, A2Flow envía un enlace a esa dirección. La dirección queda verificada cuando el usuario abre el enlace y pulsa **Verificar correo electrónico**; no hace falta que haya iniciado sesión.

| Situación | Qué ocurre |
|---|---|
| El enlace tiene más de 24 horas o la dirección ha cambiado desde entonces | El enlace se rechaza. Pulsa **Enviar correo de verificación** en la página de detalle del usuario para enviar otro. |
| Cambias una dirección verificada | **Correo verificado** se desmarca y la nueva dirección recibe un enlace. |
| Marcas **Correo verificado** tú mismo | Respondes por la dirección y no se envía ningún enlace. |
| La cuenta es una cuenta de servicio o un Superadministrador | No se envía ningún enlace. Marca **Correo verificado** tú mismo. |
| La entrega de correo está desactivada o el despliegue no tiene [URL base](../operations/configuration.md#server-settings) | No se envía ningún enlace. Marca **Correo verificado** tú mismo. |

Un usuario sin verificar puede iniciar sesión igualmente; solo deja de recibir los [correos de notificación](./notifications.md#email-delivery). **Registros de auditoría** → **Correos** muestra cada mensaje y si se envió.

### Eliminar un usuario {#deleting-a-user}

Eliminar una cuenta a la que nada más hace referencia la borra por completo. Una cuenta que todavía posee registros (cualquier cosa que haya creado o actualizado por última vez) se conserva en cambio, deshabilitada y oculta en la lista de usuarios, para que los registros que posee sigan resolviéndose a un nombre. En ambos casos, la cuenta ya no puede iniciar sesión.

Los registros nunca muestran un ID de usuario en bruto. Todas las páginas de detalle y las listas resuelven el propietario a un nombre; dos cuentas se muestran en cambio con un rótulo, porque poseen registros de distintos tenants: la cuenta interna aparece como **Usuario del sistema**, y un Superadministrador que no puedes ver aparece como **Superadministrador**.

## Inicios de sesión fallidos {#failed-sign-ins}

Las contraseñas incorrectas repetidas bloquean una cuenta durante un tiempo. Cuando el mismo nombre de usuario (y tenant) acumula el número de fallos fijado en **Inicios de sesión fallidos antes del bloqueo** dentro del plazo de **Minutos de bloqueo** (5 en 15 minutos, salvo que el tenant los haya cambiado), la pantalla de inicio de sesión rechaza incluso la contraseña correcta e indica cuántos minutos hay que esperar. El bloqueo se levanta cuando el más antiguo de esos fallos alcanza la antigüedad de **Minutos de bloqueo**. Los intentos enviados a la vez cuentan igual: no se comprueban más contraseñas de las que permite el límite, y el resto se rechaza como si la cuenta ya estuviera bloqueada.

Cada tenant define sus propios valores. Abre **Configuración de administrador** en la barra lateral de administración (se necesita el rol Administrador) para cambiarlos en tu tenant:

| Campo | Notas |
|---|---|
| **Inicios de sesión fallidos antes del bloqueo** | Cuántos fallos bloquean una cuenta. De 1 a 100; valor predeterminado: 5. |
| **Minutos de bloqueo** | Durante cuántos minutos se cuentan los fallos y cuánto tiempo permanece bloqueada una cuenta. De 1 a 1440 (un día); valor predeterminado: 15. |

Un Superadministrador edita esos mismos dos campos en la página de detalle de un tenant, en **Tenants**, o abre **Configuración de administrador** mientras actúa como ese tenant. Las cuentas que no pertenecen a ningún tenant, como `root`, siempre usan los valores predeterminados.

Un inicio de sesión correcto pone a cero el recuento de fallos de la cuenta. Un nombre de usuario que no existe se bloquea tras el mismo número de fallos, de modo que un bloqueo nunca revela si una cuenta existe. Nadie tiene que desbloquear una cuenta: el bloqueo se levanta solo.

Con la [autenticación en dos pasos](#two-factor-authentication), un código incorrecto también cuenta como fallo, y una contraseña correcta no pone nada a cero hasta que también se acepta el código.

## Autenticación en dos pasos {#two-factor-authentication}

Con la autenticación en dos pasos activada, iniciar sesión requiere, además de tu contraseña, un código de una aplicación de autenticación en tu teléfono. Sirve cualquier aplicación que lea un código QR TOTP estándar, por ejemplo:

- Google Authenticator
- Microsoft Authenticator
- FreeOTP

Solo se aplica al inicio de sesión con contraseña. Iniciar sesión mediante [inicio de sesión único](./single-sign-on.md) nunca pide un código: pedir o no un segundo factor depende del proveedor de identidad.

| Quién | Dónde | Qué |
|---|---|---|
| Tú | La tarjeta **Autenticación en dos pasos** de **Perfil** | Activarla o desactivarla para ti |
| Un administrador | La casilla **Autenticación en dos pasos** de la página de detalle de un usuario en **Usuarios** | Activarla o desactivarla para un usuario del tenant |
| Un administrador | **Exigir autenticación en dos pasos** en **Configuración de administrador** | Exigirla a todos los del tenant |

### Activarla {#turning-it-on}

1. Abre **Perfil** desde el botón de perfil de la barra de la aplicación.
2. En la tarjeta **Autenticación en dos pasos**, introduce tu **Contraseña actual** y haz clic en **Activar**.

La aplicación todavía no queda registrada: lo haces la próxima vez que inicies sesión. Hasta entonces, la tarjeta indica que registrarás una aplicación de autenticación la próxima vez que inicies sesión.

### Iniciar sesión con un código {#signing-in-with-a-code}

```mermaid
flowchart LR
  A[Usuario y contraseña] --> B{¿Aplicación registrada?}
  B -- No --> C[Escanear el código QR<br/>e introducir el código]
  B -- Sí --> D[Introducir el código]
  C --> E[Sesión iniciada]
  D --> E
```

La primera vez, la página de inicio de sesión muestra un código QR una vez aceptada la contraseña:

1. En tu aplicación de autenticación, añade una cuenta y escanea el código QR. Si la cámara no puede leerlo, escribe la clave que aparece debajo.
2. Introduce el código de 6 dígitos que muestra la aplicación en **Código de autenticación** y haz clic en **Verificar**.

A partir de entonces, la página solo pide el código. Cada código se acepta una sola vez y solo durante un minuto y medio, aproximadamente, alrededor del momento en que lo muestra la aplicación; si se rechaza un código, introduce el siguiente. Introduce el código en los 5 minutos siguientes a la contraseña o vuelve a iniciar sesión desde el principio. **Volver** regresa a los campos de contraseña.

### Recordar un dispositivo {#remembering-a-device}

Para no introducir el código en un dispositivo que usas a menudo, marca **Recordar este dispositivo durante 30 días** antes de hacer clic en **Verificar**. Durante los 30 días siguientes, ese navegador solo pide tu contraseña, incluso después de cerrar sesión. Pasado ese plazo, introduce un código y vuelve a marcar la casilla.

No la marques en un ordenador compartido. Un navegador recuerda a un solo usuario a la vez: si otra persona marca la casilla en el mismo navegador, te vuelve a pedir un código.

En estos casos, todos los dispositivos que hayas hecho recordar vuelven a pedir un código:

- Tú o un administrador cambiáis tu contraseña.
- Se desactiva la autenticación en dos pasos o registras una aplicación nueva.

Borrar las cookies de un navegador tiene el mismo efecto en ese navegador. Si pierdes un dispositivo recordado, cambia tu contraseña.

### Desactivarla, y un teléfono perdido {#turning-it-off}

Para desactivarla tú mismo, introduce tu **Contraseña actual** en la tarjeta **Autenticación en dos pasos** y haz clic en **Desactivar**. La aplicación registrada se elimina con ella.

Si pierdes tu teléfono, pídeselo a un administrador. En tu página de detalle en **Usuarios**, el administrador desmarca **Autenticación en dos pasos** y hace clic en **Guardar**, lo que elimina la aplicación registrada. Si debes seguir usando la autenticación en dos pasos, la vuelve a marcar y guarda: registras una aplicación nueva la próxima vez que inicies sesión. Una insignia **2FA** junto al avatar indica que un usuario ha registrado una aplicación.

### Exigirla en el tenant {#requiring-it}

Un administrador abre **Configuración de administrador** y marca **Exigir autenticación en dos pasos**. Un Superadministrador encuentra la misma casilla en la página de detalle de un tenant en **Tenants**. A partir de entonces:

- Todos los del tenant que inicien sesión con contraseña necesitan un código. Quien no tenga una aplicación registrada la registra en su próximo inicio de sesión.
- La tarjeta **Autenticación en dos pasos** de **Perfil** indica que el tenant la exige y no ofrece forma de desactivarla.
- Quien ya haya iniciado sesión sigue con la sesión abierta; el requisito se aplica desde su próximo inicio de sesión.

Las cuentas que no pertenecen a ningún tenant, como `root`, no se ven afectadas por la configuración de ningún tenant, pero pueden activarla por su cuenta.

## El Vault del tenant {#tenant-vault}

Los [secretos de tipo Vault](./secrets.md) de un tenant se leen de un HashiCorp Vault (solo KV v2). Un tenant puede conectar **su propio** Vault; el que no lo hace lee del **Vault global** que un Superadministrador configura en [Configuración del sistema](./system-settings.md#global-vault), iniciando sesión con la [credencial del Vault global](#global-vault-credential) propia del tenant.

```mermaid
flowchart LR
  S["Secreto de tipo Vault"] --> Q{"¿El tenant tiene su propio Vault?"}
  Q -- sí --> T["El Vault del tenant<br/>Montaje de Vault / Ruta de Vault indicados en el secreto"]
  Q -- no --> G["El Vault global<br/>Montaje de Vault / Ruta de Vault indicados en el secreto,<br/>leído con la credencial propia del tenant"]
```

Para conectar el Vault propio del tenant, abre **Configuración de administrador** en la barra lateral de administración (se necesita el rol Administrador). Un Superadministrador abre la misma página mientras actúa como ese tenant.

| Campo | Notas |
|---|---|
| **Dirección de Vault** | La dirección del Vault, que empieza por `http://` o `https://`. Debe ser accesible en una dirección pública: se rechazan las direcciones de una red privada o de la máquina local. Déjala vacía y guarda para desconectar el Vault del tenant, lo que también elimina la credencial guardada; el tenant vuelve entonces al Vault global. |
| **Método de autenticación de Vault** | **Token** para un token estático, o **AppRole** para un ID de rol y un ID de secreto que A2Flow intercambia por un token de corta duración. |
| **ID de rol de Vault** / **Montaje de AppRole** | Solo para AppRole. El montaje predeterminado es `approle`. |
| **Token de Vault** / **ID de secreto de Vault** | La credencial del método elegido. Nunca se vuelve a mostrar: una vez guardada, el campo indica «Guardado: déjalo vacío para conservarlo». Cambiar el método de autenticación o la **Dirección de Vault** obliga a introducir una nueva. |

Guardar una dirección sin credencial, o AppRole sin ID de rol, se rechaza con un error. Un tenant que no tenga Vault propio ni credencial para el global no puede resolver sus secretos de tipo Vault.

## El LLM del tenant {#tenant-llm}

Los agentes se ejecutan con el LLM definido en [Configuración del sistema](./system-settings.md#llm). Un Superadministrador puede dar a un tenant uno propio —otro modelo, o la clave de API del propio tenant, por ejemplo para facturar su uso por separado— y decide quién lo introduce.

Abre el tenant en **Tenants** y elige **Quién configura el LLM**:

| Opción | Qué ocurre |
|---|---|
| **Predeterminado del sistema** | El tenant usa el LLM del sistema. Un tenant nuevo empieza así, salvo que un Superadministrador haya [elegido otro valor predeterminado](./system-settings.md#llm) en Configuración del sistema. |
| **Lo configura un superadministrador** | Los campos **Modelo** y **Clave de API** aparecen en la página del tenant y el Superadministrador los rellena. |
| **Lo configura el administrador del tenant** | Los Administradores del tenant los introducen en **Configuración de administrador**, en una sección **LLM** que solo aparece en un tenant con esta opción. Hasta que lo hagan, los agentes del tenant no se ejecutan. |

Los dos campos funcionan como en [Configuración del sistema](./system-settings.md#llm) y la clave de API es **solo de escritura**. Lo que significa un campo vacío depende de quién los rellena:

| Quién configura el LLM | Un campo vacío |
|---|---|
| **Lo configura un superadministrador** | Usa el valor del sistema, de modo que un tenant puede cambiar solo el modelo y conservar la clave del sistema, o al revés. |
| **Lo configura el administrador del tenant** | Nada recurre al LLM del sistema: el modelo y una clave de API propia del tenant son obligatorios, y guardar uno sin el otro se rechaza con un error. Hasta que ambos estén configurados, los agentes del tenant se detienen con un error, así que su uso nunca se factura a la clave del sistema. |

En **Configuración de administrador**, los administradores del tenant eligen cómo se proporciona la **Clave de API**: **Introducir valor**, o **Usar un secreto** para elegir una entrada de los [secretos](./secrets.md) del tenant, por ejemplo una guardada en HashiCorp Vault. El secreto se lee cada vez que se ejecuta un agente, así que una clave rotada allí se aplica sin volver a guardar. Si no se puede leer, el agente se detiene con un error en lugar de pasar a la clave del sistema. Un superadministrador siempre introduce la clave directamente: una clave que paga el sistema nunca va a los secretos de un tenant, que los servidores MCP de ese tenant podrían usar.

Lo introducido se conserva al cambiar de opción, pero solo se aplica mientras esté elegida una de las dos últimas. La excepción es elegir **Lo configura el administrador del tenant**: borra el modelo, la clave de API y el secreto elegido, de modo que los administradores del tenant empiezan con los campos vacíos y no con lo que introdujo un superadministrador.

## Tu propia cuenta {#your-own-account}

Haz clic en el botón de perfil de la barra de la aplicación y elige **Perfil** para revisar tu propia cuenta. La página se abre con una tarjeta de identidad (un banner, tu avatar sobre su borde inferior, tu nombre visible como encabezado y, a su lado, tu `@username`, tus roles y tus píldoras de estado), seguida de dos tarjetas de solo lectura, una tarjeta **Preferencias**, una tarjeta **Contraseña**, una tarjeta **Autenticación en dos pasos** y una tarjeta **Personal Access Tokens (PAT)**:

| Tarjeta | Muestra |
|---|---|
| **Cuenta** | Nombre de usuario, correo electrónico, nombre y apellidos |
| **Acceso** | Roles, Roles de los grupos y Grupos |
| **Preferencias** | El [idioma](#language) en que se muestran las pantallas |
| **Contraseña** | El formulario para [cambiar tu contraseña](#password) |
| **Autenticación en dos pasos** | Si también inicias sesión con un código, y el interruptor para [activarla o desactivarla](#two-factor-authentication) |
| **Personal Access Tokens (PAT)** | Tus [tokens](./personal-access-tokens.md) para programas que llaman a la API, con **Emitir token** mientras tu tenant [permita que los miembros emitan los suyos](./personal-access-tokens.md#letting-members-issue-their-own) |

**Cuenta** y **Acceso** son de solo lectura: para cambiar esos atributos se necesitan el rol Administrador y la página de detalle de usuario de administración. Lo que puedes editar por tu cuenta es tu idioma, tu contraseña, la autenticación en dos pasos, tus Personal Access Tokens y tu avatar, que se edita haciendo clic en él.

### Idioma {#language}

Las pantallas de A2Flow están disponibles en English, 日本語, Español, 简体中文, 한국어 y Français. Cada idioma aparece con su propio nombre, para que encuentres el tuyo sea cual sea el idioma de la pantalla.

1. Abre **Perfil** desde el botón de perfil de la barra de la aplicación.
2. En la tarjeta **Preferencias**, elige un **Idioma**. La pantalla cambia al instante y se mantiene en ese idioma en todos los navegadores en los que inicies sesión.

Si eliges **Usar el idioma del navegador**, la opción predeterminada, la elección queda en manos de la configuración de idioma de tu navegador. Un navegador configurado en un idioma distinto de estos recibe inglés.

| Situación | Idioma que se muestra |
|---|---|
| Sesión iniciada, con un idioma elegido | Ese idioma |
| Sesión iniciada, siguiendo al navegador | El del navegador o, si no, inglés |
| La página de inicio de sesión | El último idioma usado en este navegador o, si no, el del navegador |
| Actuando como otro usuario ([suplantación](../concepts/impersonation.md)) | El tuyo, para que puedas leer la pantalla. El control **Idioma** está deshabilitado |

El idioma abarca lo que dice el propio A2Flow: el texto de las pantallas, los mensajes y errores de validación, y la redacción de sus propias notificaciones. Lo siguiente se queda tal como se escribió:

- Todo lo que hayan escrito personas o agentes: nombres, descripciones, títulos de aprobaciones, respuestas del chat. El agente responde en el idioma de la conversación, no en el que se configura aquí.
- El motivo técnico adjunto a algunos errores, que se muestra en inglés después del mensaje traducido.
- Los [correos de notificación](./notifications.md#email-delivery), que están en inglés.

### Contraseña {#password}

1. Abre **Perfil** desde el botón de perfil de la barra de la aplicación.
2. En la tarjeta **Contraseña**, escribe tu **Contraseña actual**, luego una **Nueva contraseña** de 12 a 72 caracteres y la misma otra vez en **Confirma la nueva contraseña**.
3. Haz clic en **Cambiar contraseña**.

El navegador desde el que la cambias mantiene la sesión iniciada; en todos los demás navegadores con tu sesión iniciada, esta se cierra. El cambio se rechaza con un error si la contraseña actual es incorrecta, lo que además cuenta como un [inicio de sesión fallido](#failed-sign-ins), o si la nueva es igual a la actual.

La tarjeta no se muestra para una cuenta que solo inicia sesión mediante [inicio de sesión único](./single-sign-on.md), ya que no tiene contraseña. Se desactiva mientras actúas como otro usuario.

#### Una contraseña establecida por un administrador {#password-set-by-an-admin}

Cuando un administrador crea tu cuenta o te establece una contraseña nueva, debes sustituirla por una que solo tú conozcas antes de poder hacer cualquier otra cosa:

```mermaid
flowchart LR
  A[Un administrador crea tu cuenta<br/>o establece una contraseña nueva] --> B[Inicias sesión]
  B --> C[Pantalla Cambia tu contraseña]
  C -- Cambiar contraseña --> D[La página a la que ibas]
  C -- Cerrar sesión --> E[Sesión cerrada]
```

La pantalla **Cambia tu contraseña** tiene los mismos tres campos que la tarjeta **Contraseña**. No se abre ninguna otra pantalla hasta que cambies la contraseña.

A estas cuentas nunca se les pide:

- `root` y el `admin` inicial, creados cuando A2Flow arranca por primera vez; consulta [Usuarios iniciales](../operations/configuration.md#seeded-users)
- Las cuentas creadas al [registrarse](../getting-started/sign-up.md)
- Un administrador que establece su propia contraseña en la página de detalle de **Usuarios**

### Avatares {#avatars}

Todos los usuarios tienen un avatar, que se muestra en el botón de perfil y en la lista y la página de detalle de usuarios de administración. De forma predeterminada se genera a partir del tenant y el nombre de usuario, por lo que no se guarda ninguna imagen y el mismo nombre de usuario en dos tenants obtiene dos caras distintas.

Al hacer clic en el avatar de tu página de Perfil se abre un diálogo con dos formas de cambiarlo:

- **Subir** una imagen personalizada: PNG, JPEG, WebP o GIF, de hasta 2 MB. La subida se aplica de inmediato y cierra el diálogo. Al quitarla se vuelve al avatar generado.
- **Personalizar** el avatar generado editando la paleta de colores con la que se dibuja. La paleta es lo único del diálogo que queda sin guardar: **Restablecer valores predeterminados** devuelve las muestras a su estado inicial, **Guardar** las aplica y al cerrar el diálogo se descarta lo que no se haya guardado.

| Prioridad | Se usa cuando |
|---|---|
| 1. Imagen subida | Se ha subido una imagen |
| 2. Avatar generado, paleta personalizada | Se ha guardado una paleta |
| 3. Avatar generado, paleta predeterminada | Ninguna de las anteriores |

La semilla sigue decidiendo dónde cae cada color, de modo que los usuarios se distinguen visualmente incluso con una paleta compartida. Una paleta idéntica a la predeterminada se guarda como ausencia de paleta, así que restablecer y guardar la borra de verdad. La edición del avatar es solo de autoservicio: la página de detalle de usuario de administración muestra el avatar en modo de solo lectura.

## Grupos de usuarios {#user-groups}

Abre **Grupos de usuarios** en la barra lateral de administración para gestionar los grupos: conjuntos de usuarios con nombre que conceden sus roles a todos sus miembros. Un grupo pertenece a exactamente un tenant y su nombre es único dentro de él.

| Campo | Notas |
|---|---|
| **Nombre** | Único dentro del tenant. |
| **Descripción** | Texto libre. |
| **Roles concedidos** | Los tienen todos los miembros, además de sus propias concesiones. |
| **Miembros** | Las cuentas del grupo. |
| **Grupo del IdP** | Opcional. Vincula el grupo a un grupo del proveedor de identidad del tenant; consulta [Inicio de sesión único](./single-sign-on.md#groups-and-roles). Los miembros de ese grupo los gestiona el IdP y no se pueden editar a mano: **Miembros** es de solo lectura y dice «Gestionado por tu IdP». |
| **Etiquetas** | Sirven para clasificar grupos y se comparten con las demás secciones que admiten etiquetas. Una etiqueta de control de acceso aquí concede a todos los miembros acceso a los registros que la llevan. |

**Roles concedidos** usa el mismo selector que las páginas de Usuarios, menos **Superadministrador**: un grupo nunca puede concederlo, y la opción está oculta para todos, incluidos los Superadministradores. Como un Superadministrador no pertenece a ningún tenant, tampoco puede ser miembro.

**Etiquetas** es el mismo vocabulario de todo el tenant que comparten los secretos y los demás registros etiquetables. El formulario de creación y la página de detalle incluyen un selector de **Etiquetas**, y la lista tiene una columna **Etiquetas** filtrable; consulta [Etiquetas](./tags.md). Un grupo es también donde se concede el acceso: adjuntar una [etiqueta de control de acceso](./tags.md#access-control-tags) a un grupo permite a sus miembros ver los registros que la llevan, y un administrador puede adjuntar esa etiqueta a un grupo sin tenerla él mismo.

Los **Miembros** se muestran como chips que se pueden quitar; **Seleccionar miembros…** abre una tabla paginada y filtrable con los usuarios del tenant. Las cuentas de ámbito de plataforma se omiten, porque no pertenecen a ningún tenant. Al indicar miembros se reemplaza toda la pertenencia; si no tocas el campo al editar, se mantiene como está. La misma pertenencia se puede editar desde el lado de cada [usuario](./users-and-groups.md#users).

Nada se copia en el registro del usuario, así que cambiar los roles o los miembros de un grupo surte efecto para todos los afectados en su siguiente solicitud. **Eliminar** un grupo no afecta a las cuentas, pero les quita los roles que les concedía.

Escribir en esta sección requiere el rol Administrador. La lectura sigue abierta, así que quien no lo tenga sigue viendo la lista y una página de detalle de solo lectura.

## Tenants {#tenants}

Abre **Tenants** en la barra lateral de administración para gestionar los tenants: el límite organizativo de nivel superior para la multitenencia. Lo que ese límite significa para todo lo demás, y cómo un Superadministrador elige el tenant con el que actuar, se explica en [Tenants](../concepts/tenants.md); esta sección trata de los propios registros.

A diferencia de todas las demás secciones de administración, esta es **solo para Superadministradores** (el administrador de un tenant cambia su bloqueo de inicio de sesión, su propio Vault, su [inicio de sesión único](./single-sign-on.md) y, si un Superadministrador se lo cede, su LLM en **Configuración de administrador**). Está oculta en la barra lateral y en la página de bienvenida para todos los demás roles, y las escrituras de cualquier otra persona se rechazan.

| Campo | Notas |
|---|---|
| **Nombre para mostrar** | El rótulo legible para las personas. Único. |
| **Nombre** | Un identificador apto para URL, en minúsculas y kebab-case. Único y no editable después de crearlo. |
| **Habilitado** | Desmárcalo para desactivar un tenant sin eliminarlo: sus usuarios ya no pueden iniciar sesión, y a quienes ya la tengan iniciada se les cierra en su siguiente solicitud. |
| **Inicios de sesión fallidos antes del bloqueo** / **Minutos de bloqueo** | Cómo bloquean los inicios de sesión fallidos las cuentas del tenant; consulta [Inicios de sesión fallidos](#failed-sign-ins). |
| **Quién configura el LLM** | Si el tenant usa el LLM del sistema o uno introducido por un Superadministrador o por el administrador del tenant; consulta [El LLM del tenant](#tenant-llm). |
| **Iniciar sesión en el Vault global** | Márcalo para registrar la credencial del tenant para el Vault global; consulta más abajo. |

### La credencial del Vault global {#global-vault-credential}

Un tenant sin Vault propio lee el [Vault global](./system-settings.md#global-vault) con una credencial que pertenece solo al tenant. Únicamente un Superadministrador la registra, en la página de detalle del tenant; el administrador del propio tenant nunca la ve.

| Campo | Notas |
|---|---|
| **Iniciar sesión en el Vault global** | Muestra los campos de abajo. Desmárcalo y guarda para eliminar la credencial guardada. |
| **Método de autenticación de Vault** | **Token** o **AppRole**, igual que para el [Vault propio de un tenant](#tenant-vault). |
| **ID de rol de Vault** / **Montaje de AppRole** | Solo para AppRole. El montaje predeterminado es `approle`. |
| **Token de Vault** / **ID de secreto de Vault** | De solo escritura, como cualquier otra credencial de Vault. Cambiar el método de autenticación obliga a introducir una nueva. |

Emite la credencial en Vault con una política que permita leer solo los datos de este tenant. Esa política es lo que mantiene separados a los tenants en el Vault global: un secreto puede indicar cualquier **Montaje de Vault** y **Ruta de Vault**, y Vault rechaza la lectura si la credencial del tenant no los cubre.

En el primer arranque se crea un tenant **Default** que contiene el usuario `admin` inicial. No se puede eliminar un tenant mientras tenga algún usuario asignado: primero reasigna o elimina esas cuentas.
