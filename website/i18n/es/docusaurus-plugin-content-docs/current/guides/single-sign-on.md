---
title: Inicio de sesión único
sidebar_position: 3
---

# Inicio de sesión único

Cada [tenant](../concepts/tenants.md) puede conectar un **proveedor de identidad (IdP)** que hable OpenID Connect o SAML 2.0, como Microsoft Entra ID, Okta, Keycloak o AD FS. Su personal inicia sesión entonces con la cuenta de la empresa en lugar de una contraseña propia de A2Flow. El primer inicio de sesión crea la cuenta de A2Flow, y los grupos del IdP deciden a qué [grupos de usuarios](./users-and-groups.md#user-groups) pertenece la persona y, por tanto, qué roles tiene.

Las contraseñas siguen funcionando junto al inicio de sesión único. Las cuentas de Superadministrador no pertenecen a ningún tenant y siempre inician sesión con contraseña.

## Cómo funciona {#how-it-works}

```mermaid
sequenceDiagram
  participant B as Tu navegador
  participant A as A2Flow
  participant I as Tu IdP
  B->>A: Escribes el nombre del tenant y pulsas Iniciar sesión con SSO
  A-->>B: Te envía a tu IdP
  B->>I: Inicias sesión con la cuenta de la empresa
  I-->>B: Te devuelve a A2Flow
  B->>A: Entrega la respuesta del IdP
  A->>A: Busca o crea tu cuenta y actualiza tus grupos
  A-->>B: Has iniciado sesión
```

## Antes de empezar {#before-you-start}

- Necesitas el rol Administrador en el tenant.
- Un operador debe haber definido la URL base del despliegue al desplegar; consulta [Configuración del servidor](../operations/configuration.md#server-settings). Mientras no esté definida, **Configuración de administrador** muestra un aviso en lugar de las direcciones que hay que registrar en tu IdP y el inicio de sesión único no está disponible.
- Con OpenID Connect, A2Flow debe poder llegar a tu IdP en una dirección pública. Un IdP en una red privada solo funciona cuando el operador ha permitido su host; consulta [Inicio de sesión único](../operations/configuration.md#single-sign-on) en la referencia de configuración. Con SAML, A2Flow nunca contacta con el IdP: tu navegador lleva todo de uno a otro.
- Con SAML, A2Flow debe abrirse por HTTPS (o en `localhost`): el navegador solo conserva el inicio de sesión en curso a la vuelta del IdP cuando la conexión es segura.

Para probar el inicio de sesión único sin un IdP propio, inicia el Keycloak que incluye la pila de Docker Compose; consulta [Probar el inicio de sesión único con Keycloak](../getting-started/docker-compose.md#keycloak).

## Configurarlo {#set-it-up}

Abre **Configuración de administrador** en la barra lateral de administración y busca la sección **Inicio de sesión único**. En **Protocolo**, elige el que habla tu IdP (**OpenID Connect** o **SAML 2.0**) y sigue los pasos correspondientes de abajo. Un tenant usa un solo protocolo a la vez.

Estos campos son los mismos para los dos protocolos:

| Campo | Notas |
|---|---|
| **Habilitar el inicio de sesión único** | El interruptor. Para activarlo hace falta la configuración del protocolo elegido: con OpenID Connect, la URL del emisor, el ID de cliente y el secreto de cliente; con SAML, los metadatos del IdP. |
| **Protocolo** | **OpenID Connect** o **SAML 2.0**. Al cambiar se conserva la configuración del otro protocolo, así que no hace falta volver a introducirla, pero guardar el cambio desvincula todas las cuentas de su identidad en el IdP; consulta [Qué debes saber](#things-to-know). |
| **Claim de grupos** / **Atributo de grupos** | El nombre del claim del token de ID (OpenID Connect) o del atributo de la aserción (SAML) que lista los grupos de una persona. `groups`, salvo que tu IdP use otro nombre. |
| **Confiar en las direcciones de correo de este IdP** | Desactivado por defecto. Permite que A2Flow vincule una cuenta existente por dirección de correo aunque el IdP no marque la dirección como verificada. Microsoft Entra ID lo necesita, y también cualquier IdP SAML, porque SAML no tiene forma de marcar una dirección como verificada. |

### Con OpenID Connect {#set-up-oidc}

1. En tu IdP, registra una aplicación nueva para A2Flow: una aplicación web con un secreto de cliente. Anota su URL del emisor, su ID de cliente y su secreto de cliente.
2. En A2Flow, pulsa **Copiar** junto a **URI de redirección** y registra esa dirección como URI de redirección de la aplicación en tu IdP. Si tus usuarios abren A2Flow en la dirección propia de tu tenant, registra también **URI de redirección (dirección del tenant)**.
3. En tu IdP, haz que el token de ID de la aplicación lleve la lista de grupos de cada persona (el claim de grupos). Olvidarlo quita los roles; consulta [Qué debes saber](#things-to-know).
4. Rellena la sección con ayuda de la tabla siguiente y marca **Habilitar el inicio de sesión único**.
5. Guarda. Al guardar se comprueba que la URL del emisor sea una dirección permitida (`https`, o un host que el operador haya permitido) y, si **Habilitar el inicio de sesión único** está marcado, que la URL del emisor, el ID de cliente y el secreto de cliente estén rellenados. No se contacta con el IdP, así que la prueba real es el último paso.
6. En cada grupo de usuarios que deba seguir a un grupo del IdP, abre **Grupos de usuarios**, abre el grupo y rellena **Grupo del IdP**; consulta [Grupos y roles](#groups-and-roles).
7. Pruébalo: abre la pantalla de inicio de sesión, escribe el nombre del tenant y pulsa **Iniciar sesión con SSO**.

| Campo | Notas |
|---|---|
| **URL del emisor** | El emisor OpenID Connect de tu IdP, como `https://idp.example.com`. |
| **ID de cliente** | El ID de cliente de la aplicación en tu IdP. |
| **Secreto de cliente** | Elige cómo se proporciona. **Introducir valor**: solo de escritura, nunca se vuelve a mostrar; una vez guardado, el campo dice «Guardado: déjalo vacío para conservarlo». **Usar un secreto**: elige una entrada de los [secretos](./secrets.md) del tenant, local o guardada en HashiCorp Vault. Se lee en cada inicio de sesión, así que un secreto rotado allí se aplica sin volver a guardar aquí. |
| **URI de redirección** | Solo lectura. La dirección que hay que registrar en tu IdP; todos los tenants usan la misma. |
| **URI de redirección (dirección del tenant)** | Solo lectura. Adonde vuelve un inicio de sesión que empezó en la dirección propia de tu tenant; consulta [En la dirección de tu tenant](#tenant-address). Regístrala también si tus usuarios abren A2Flow allí. No se muestra cuando la dirección del despliegue es una dirección IP. |

### Con SAML {#set-up-saml}

1. En A2Flow, elige **SAML 2.0** en **Protocolo**. La sección muestra **ID de entidad del SP** y **URL de ACS**.
2. En tu IdP, registra una aplicación SAML nueva para A2Flow. Pulsa **Copiar** junto a cada uno e introduce **ID de entidad del SP** como ID de entidad de la aplicación (también llamado identificador o audiencia) y **URL de ACS** como URL del servicio consumidor de aserciones (también llamada URL de respuesta). Si tus usuarios abren A2Flow en la dirección propia de tu tenant, añade **URL de ACS (dirección del tenant)** como segunda URL de ACS.
3. En tu IdP, haz que la aserción lleve, como atributos, la dirección de correo de la persona y la lista de sus grupos. Olvidar los grupos quita los roles; consulta [Qué debes saber](#things-to-know). El IdP debe firmar sus respuestas, cosa que todos los IdP hacen por defecto.
4. Descarga los metadatos SAML del IdP, un documento XML que la mayoría de los IdP ofrecen como «metadatos de federación» o «metadatos del IdP», y pega el documento completo en **Metadatos del IdP (XML)**.
5. Rellena **Atributo de grupos** con el nombre del atributo del paso 3, marca **Confiar en las direcciones de correo de este IdP** si las cuentas existentes deben vincularse por dirección de correo, y marca **Habilitar el inicio de sesión único**.
6. Guarda. Al guardar se comprueba que los metadatos indiquen el IdP, su dirección de inicio de sesión y un certificado de firma. No se contacta con el IdP, así que la prueba real es el último paso.
7. En cada grupo de usuarios que deba seguir a un grupo del IdP, abre **Grupos de usuarios**, abre el grupo y rellena **Grupo del IdP**; consulta [Grupos y roles](#groups-and-roles).
8. Pruébalo: abre la pantalla de inicio de sesión, escribe el nombre del tenant y pulsa **Iniciar sesión con SSO**.

| Campo | Notas |
|---|---|
| **Metadatos del IdP (XML)** | El documento de metadatos del IdP, pegado tal cual. A2Flow lee de él el nombre del IdP, su dirección de inicio de sesión y sus certificados de firma, y solo acepta respuestas firmadas con uno de esos certificados. |
| **ID de entidad del SP** | Solo lectura. El nombre que A2Flow da a tu tenant, para registrarlo en tu IdP. Cada tenant tiene el suyo. |
| **URL de ACS** | Solo lectura. Adonde el IdP devuelve a las personas; todos los tenants usan la misma. |
| **URL de ACS (dirección del tenant)** | Solo lectura. Adonde vuelve un inicio de sesión que empezó en la dirección propia de tu tenant; consulta [En la dirección de tu tenant](#tenant-address). Regístrala también si tus usuarios abren A2Flow allí. No se muestra cuando la dirección del despliegue es una dirección IP. |

A2Flow busca la dirección de correo y los nombres en los nombres de atributo que suelen usar los IdP (`email`, `mail`, `givenName`, `sn` y los nombres de claim de Microsoft Entra ID y AD FS, entre otros) y toma la identidad de la persona del sujeto de la aserción (el name ID). Un name ID transitorio, que cambia en cada inicio de sesión, se rechaza y el inicio de sesión falla: configura el IdP para que envíe uno que no cambie, como un ID persistente o la dirección de correo.

## Iniciar sesión {#signing-in}

En la pantalla de inicio de sesión, escribe el nombre del tenant en **Tenant** y pulsa **Iniciar sesión con SSO**. El botón permanece deshabilitado mientras **Tenant** esté vacío. Se te envía a tu IdP, inicias sesión allí y vuelves a A2Flow con la sesión iniciada. Iniciar sesión con nombre de usuario y contraseña funciona como antes.

Cerrar sesión en A2Flow no cierra la sesión en el IdP, así que si pulsas **Iniciar sesión con SSO** de nuevo, puede que entres directamente.

### En la dirección de tu tenant {#tenant-address}

Cada tenant puede abrirse también en su propia dirección (el nombre del tenant delante de la dirección habitual, p. ej. `acme.a2flow.example.com`), una vez que el operador ha configurado el DNS y un certificado para ella. La pantalla de inicio de sesión de esa dirección no tiene el campo **Tenant**:

| Tu tenant | Qué ocurre |
|---|---|
| Con inicio de sesión único activado | Se te envía directamente a tu IdP, sin ver la pantalla de inicio de sesión. Si llegaste por un enlace de otro sitio, la pantalla muestra **Iniciar sesión con SSO** para que lo pulses tú, de modo que ese sitio no pueda iniciar una sesión por ti. |
| Con inicio de sesión único desactivado | La pantalla solo pide **Nombre de usuario** y **Contraseña**. |

Al cerrar sesión, A2Flow muestra una página que lo confirma, con **Volver a iniciar sesión** para regresar a la pantalla de inicio de sesión. Con el inicio de sesión único activado, eso te lleva a tu IdP, que puede volver a iniciar tu sesión directamente.

Cuando falla un intento de inicio de sesión único, no se te envía de nuevo al IdP. En su lugar, la pantalla muestra **Iniciar sesión con SSO**, y **Iniciar sesión con contraseña** muestra **Nombre de usuario** y **Contraseña** para una cuenta que tenga contraseña. También puedes iniciar sesión con contraseña en la dirección habitual, escribiendo el nombre del tenant en **Tenant**.

Para iniciar sesión con contraseña sin que se te envíe al IdP (para una cuenta que no tiene identidad en el IdP), añade `?local` a la dirección de la pantalla de inicio de sesión, p. ej. `https://acme.a2flow.example.com/login?local`. La pantalla se abre entonces mostrando **Nombre de usuario** y **Contraseña**.

## Mensajes de error al iniciar sesión {#sign-in-errors}

Un intento fallido te devuelve a la pantalla de inicio de sesión con uno de estos mensajes.

| Mensaje | Qué significa y qué hacer |
|---|---|
| El inicio de sesión único no está disponible para este tenant. | El nombre del tenant es incorrecto, el tenant está deshabilitado, su inicio de sesión único no está configurado o está desactivado, su secreto de cliente sale de un secreto que no se puede leer (renombrado, eliminado o en un Vault inaccesible) o sus metadatos SAML ya no se pueden leer. A2Flow no dice cuál de los casos es a propósito, para que el mensaje no sirva para averiguar qué tenants existen. Revisa el nombre y, si sigue igual, pregunta al administrador de tu tenant. |
| Error en el inicio de sesión único. Inténtalo de nuevo. | El intercambio con el IdP no se completó (con SAML, también cuando la respuesta del IdP no está firmada con un certificado de los metadatos pegados, va dirigida a otro ID de entidad del SP u otra URL de ACS, ha caducado o nadie la pidió, como un inicio de sesión empezado desde el portal del propio IdP), o el IdP no envió ninguna dirección de correo o envió una que no es utilizable, o dos cuentas del tenant comparten tu dirección de correo, o una cuenta con tu dirección ya está vinculada a otra identidad del IdP, o la dirección de correo del IdP no es de confianza y ya existe una cuenta de A2Flow con esa dirección. En este último caso pide al administrador de tu tenant que active **Confiar en las direcciones de correo de este IdP** o que cambie la dirección de correo de una de las dos cuentas. En los demás casos inténtalo de nuevo; si sigue fallando, pide al administrador de tu tenant que revise la configuración y la aplicación registrada en el IdP. |
| Tu cuenta está deshabilitada. | Tu cuenta de A2Flow o todo tu tenant está deshabilitado, o la cuenta se eliminó. Un administrador puede volver a activar la cuenta con **Habilitado**. |
| Tu cuenta del proveedor de identidad no tiene permiso para iniciar sesión en A2Flow. | Todavía no tienes cuenta en A2Flow y no perteneces a ningún grupo del IdP al que esté asignado un grupo de usuarios, o el IdP omitió tu lista de grupos porque perteneces a muchísimos. Pide al administrador del IdP que te añada a un grupo asignado. |

## Cómo se asocia cada persona a una cuenta {#account-matching}

En cada inicio de sesión, A2Flow busca la cuenta en este orden:

1. Se usa **una cuenta ya vinculada a esta identidad del IdP**.
2. Se vincula, una sola vez, **una cuenta existente con la misma dirección de correo**. La dirección se compara sin distinguir mayúsculas y minúsculas, y solo se acepta si el IdP la marca como verificada o si **Confiar en las direcciones de correo de este IdP** está activado. Debe coincidir exactamente una cuenta sin vincular; si coinciden dos o más, el inicio de sesión falla.
3. **Si no, se crea una cuenta nueva**, pero solo para una persona que pertenezca al menos a un grupo del IdP al que esté asignado un grupo de usuarios. Cualquier otra persona es rechazada. Nunca se crea una cuenta nueva para una dirección de correo que ya tiene una cuenta del tenant, ni cuando la dirección de correo del IdP no es utilizable; en esos casos el inicio de sesión falla.

Una cuenta nueva toma su nombre de usuario del nombre de usuario preferido del IdP o, si no lo hay, de la parte de la dirección de correo anterior a la `@`. Los caracteres que no sean letras, dígitos, `.`, `_` o `-` se eliminan, el nombre pasa a ser `user` si queda muy poco, y se añade `-2`, `-3` y así sucesivamente cuando el nombre ya está en uso. El nombre y los apellidos vienen del IdP. La cuenta no tiene roles directos ni contraseña: sus roles vienen de sus grupos, y un administrador puede establecer una contraseña más adelante como alternativa, que el usuario debe cambiar en su próximo inicio de sesión.

El nombre y la dirección de correo de una cuenta existente nunca se sobrescriben con los del IdP.

## Grupos y roles {#groups-and-roles}

En cada grupo de usuarios, **Grupo del IdP** contiene el valor que el claim de grupos del IdP (o, con SAML, el atributo de grupos) lista para ese grupo. Microsoft Entra ID envía el id de objeto del grupo, no su nombre, así que introduce ese id. La coincidencia es exacta y distingue mayúsculas de minúsculas.

En cada inicio de sesión SSO, para cada grupo de usuarios que tenga un **Grupo del IdP**:

- la persona se une al grupo cuando el claim contiene el valor, y
- lo abandona cuando no lo contiene.

Los grupos de usuarios sin **Grupo del IdP** y los roles concedidos directamente a una cuenta nunca se tocan. Los cambios de grupos hechos en el IdP surten efecto en el siguiente inicio de sesión SSO de la persona, no al instante.

Los miembros de un grupo con **Grupo del IdP** los gestiona el IdP y no se pueden editar a mano. En la página del grupo, la lista de **Miembros** es de solo lectura y dice «Gestionado por tu IdP», y tampoco se puede añadir ni quitar un grupo así en los **Grupos** de un usuario. Si rellenas **Grupo del IdP** en un grupo que ya tiene miembros, estos se quedan hasta el siguiente inicio de sesión SSO de cada uno.

## Qué debes saber {#things-to-know}

| Situación | Qué ocurre |
|---|---|
| El IdP no envía el claim de grupos, o el nombre de **Claim de grupos** (o **Atributo de grupos**) no coincide | Todas las personas que inician sesión salen de todos los grupos asignados y pierden los roles que esos grupos les daban. Comprueba el claim en el IdP antes de habilitar el inicio de sesión único. |
| Microsoft Entra ID | Envía ids de objeto de grupo, no nombres. Para una persona que está en muchísimos grupos, omite la lista. A2Flow conserva entonces las pertenencias actuales de esa persona y no puede crearle una cuenta nueva. Con SAML, su atributo de grupos se llama `http://schemas.microsoft.com/ws/2008/06/identity/claims/groups`; introdúcelo en **Atributo de grupos**. |
| Cambias **Protocolo**, **URL del emisor** o **ID de cliente**, o pegas los metadatos de otro IdP | Todas las cuentas del tenant se desvinculan de su identidad del IdP, porque el IdP emite identidades distintas para una aplicación distinta. Pegar metadatos nuevos del mismo IdP (tras renovar su certificado) conserva los vínculos. Las personas se vinculan de nuevo por dirección de correo en su siguiente inicio de sesión, lo que requiere una dirección de confianza (marcada como verificada por el IdP, o con **Confiar en las direcciones de correo de este IdP** activado). Si no, el inicio de sesión falla, porque la cuenta anterior sigue teniendo esa dirección. |
| Alguien se elimina en el IdP | Ya no puede iniciar sesión mediante SSO, pero A2Flow no deshabilita su cuenta. Desmarca **Habilitado** en ella para bloquear también el inicio de sesión con contraseña. |
| Una cuenta lleva la insignia **SSO** | Ha iniciado sesión mediante inicio de sesión único. La insignia aparece en la lista de **Usuarios** y en la página de detalle de la cuenta. |
| Tus usuarios abren A2Flow en la dirección propia de tu tenant | Un inicio de sesión único que empieza allí vuelve allí, a través de **URI de redirección (dirección del tenant)** o **URL de ACS (dirección del tenant)**. Hasta que registres esa dirección en tu IdP, tu IdP rechaza el inicio de sesión. |
| El IdP SAML renueva su certificado de firma | Los inicios de sesión fallan hasta que pegues los metadatos nuevos del IdP en **Metadatos del IdP (XML)**. Muchos IdP publican el certificado nuevo antes del cambio; si pegas los metadatos entonces, los inicios de sesión siguen funcionando sin interrupción. |
| Un inicio de sesión empieza en el portal del propio IdP (un lanzador de aplicaciones) | Se rechaza: A2Flow solo acepta respuestas a un inicio de sesión que empezó en su pantalla de inicio de sesión. Haz que el icono del portal abra la dirección de A2Flow. |
| El IdP SAML cifra sus aserciones | El inicio de sesión falla: A2Flow solo acepta aserciones firmadas y sin cifrar. Desactiva el cifrado de aserciones en la aplicación de A2Flow. |
