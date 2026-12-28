---
title: Configuración del sistema
sidebar_position: 13
---

# Configuración del sistema

En Configuración del sistema se definen el servidor de correo por el que sale el [correo de notificación](./notifications.md#email-delivery) y el HashiCorp Vault global. Hay exactamente un registro de configuración para todo el despliegue, que se crea en el primer inicio con la entrega de correo **desactivada**, de modo que en una instalación nueva las notificaciones se quedan dentro de la aplicación hasta que un operador la active. La dirección en la que los usuarios abren A2Flow no se configura aquí: la define un operador al desplegar; consulta [Configuración del servidor](../operations/configuration.md#server-settings).

También guarda el [LLM](#llm) con el que se ejecutan los agentes de todos los tenants, salvo que el tenant tenga uno propio.

Abre **Configuración del sistema** en la barra lateral de administración. Igual que [Tenants](./users-and-groups.md#tenants), esta sección está reservada al **Superadministrador**: la configuración afecta a toda la plataforma y no a un tenant, así que no hay ninguna excepción para los administradores de tenant, e incluso su lectura se rechaza para cualquier otra persona.

## La configuración {#the-settings}

| Campo | Para qué sirve |
|---|---|
| **Enviar notificaciones por correo electrónico** | El interruptor general. Mientras está desactivado, las notificaciones se quedan dentro de la aplicación y no se envía nada. |
| **Host SMTP** / **Puerto SMTP** | El relé al que se entregan los mensajes. |
| **Seguridad** | **STARTTLS** (predeterminado), **SSL/TLS** (TLS implícito) o **Ninguno**. |
| **Usuario SMTP** / **Contraseña SMTP** | Credenciales de SMTP AUTH. Deja vacío el usuario si el relé no las necesita. |
| **Dirección del remitente** / **Nombre del remitente** | La dirección del remitente y el nombre opcional que se muestra junto a ella. |

Si intentas activar la entrega sin un host o sin una dirección de remitente, se rechaza, de modo que el formulario no se puede guardar en un estado que más adelante fallaría sin avisar.

Todos estos campos también se pueden definir desde el entorno, de modo que un despliegue puede incluir su configuración de correo en lugar de dejarla como un paso manual; consulta [Correo de notificación](../operations/configuration.md#notification-email). Esas variables se vuelven a aplicar en cada inicio, por lo que un valor definido así sobrescribe lo que se haya escrito aquí.

La contraseña es de **solo escritura**, el mismo tratamiento que reciben los [secretos](./secrets.md) y las contraseñas de usuario: nunca se vuelve a mostrar. Cuando hay una almacenada, el campo aparece en blanco con el texto de ejemplo «Guardado: déjalo vacío para conservarlo», y si guardas con el campo vacío se conserva la contraseña almacenada en lugar de borrarse.

## El Vault global {#global-vault}

El Vault global es el HashiCorp Vault (solo KV v2) del que leen sus [secretos de tipo Vault](./secrets.md) todos los tenants **que no tienen Vault propio**. El administrador de un tenant puede conectar en su lugar el Vault propio del tenant en [Configuración de administrador](./users-and-groups.md#tenant-vault), y ese siempre tiene prioridad.

| Campo | Para qué sirve |
|---|---|
| **Dirección de Vault global** | La dirección del Vault, que empieza por `http://` o `https://`. A diferencia del Vault propio de un tenant, puede estar en una red privada. Déjala vacía y guarda para desconectar el Vault global. |

Aquí solo se define la dirección. No hay ninguna credencial compartida: cada tenant inicia sesión con **su propia credencial**, que un Superadministrador registra en la página del tenant (consulta [La credencial del Vault global](./users-and-groups.md#global-vault-credential)). Un tenant sin credencial no puede leer el Vault global de ninguna manera.

Los tenants se mantienen separados **por el propio Vault**: un secreto se lee del **Montaje de Vault** y la **Ruta de Vault** que indica, y las políticas asociadas a la credencial del tenant deciden si esa lectura está permitida. Emite para cada tenant una credencial cuya política abarque solo los datos de ese tenant; por ejemplo, un AppRole por tenant con una política como esta para el tenant `acme`:

```hcl
path "secret/data/tenants/acme/*" {
  capabilities = ["read"]
}
```

## El límite de tenants {#tenant-limit}

El **Número máximo de Tenants** limita cuántos tenants puede tener el despliegue. Cuentan todos los tenants, también los desactivados. Deja el campo vacío para no imponer ningún límite, que es como empieza una instalación nueva.

Al alcanzar el límite no se puede crear ningún tenant más: si un Superadministrador intenta crear uno en [Tenants](./users-and-groups.md#tenants), se le rechaza con «Se ha alcanzado el número máximo de Tenants.», y lo mismo le ocurre a un visitante que intenta [registrarse](../getting-started/sign-up.md). La pantalla de inicio de sesión también deja de ofrecer **Crear una cuenta**. Bajar el límite por debajo del número actual no elimina ningún tenant; solo impide crear otros. Súbelo o vacía el campo para volver a hacer sitio.

## Conversiones de documentos simultáneas por tenant {#document-conversions}

Antes de leer una fuente de una [base de conocimiento](./knowledge-bases.md), su documento se convierte en texto. **Conversiones de documentos simultáneas por tenant** fija cuántos documentos puede convertir a la vez un tenant en cada servidor; empieza en 2. Una fuente que supera ese número espera su turno en **Leyendo**. Solo espera a las conversiones de su propio tenant: por muchas fuentes que un tenant tenga en cola, las de los demás tenants se siguen convirtiendo en paralelo.

No hay un límite entre tenants, así que el número de conversiones que se ejecutan a la vez en un servidor crece con el número de tenants que añaden documentos. Cada conversión puede usar hasta 1 GiB de memoria aproximadamente. Mantén el número lo bastante bajo para que el servidor tenga memoria para las conversiones de todos los tenants que puedan añadir documentos al mismo tiempo.

## La política de privacidad {#privacy-policy}

La **URL de la política de privacidad** es la dirección de la página en la que el operador del despliegue explica cómo se usan los datos personales de los usuarios, como su nombre y su dirección de correo electrónico. Una vez configurada, la pantalla de inicio de sesión y la de [registro](../getting-started/sign-up.md) muestran un enlace **Política de privacidad** al pie del formulario, que abre la página en una pestaña nueva. El enlace aparece en la dirección principal y en la dirección propia de cada tenant.

La dirección debe empezar por `http://` o `https://`, y puede estar en una red privada. Deja el campo vacío y guarda para quitar el enlace, que es como empieza una instalación nueva.

## El LLM {#llm}

El LLM es el modelo con el que se ejecuta cada agente y la clave con la que se accede a él. Lo que se define aquí es el LLM **del sistema**: un tenant lo usa salvo que un Superadministrador le haya dado uno propio; consulta [El LLM del tenant](./users-and-groups.md#tenant-llm).

| Campo | Para qué sirve |
|---|---|
| **Modelo** | Un nombre de modelo de Gemini como `gemini-helium` o, para cualquier otro proveedor, `litellm:<proveedor>/<modelo>`, por ejemplo `litellm:openai/gpt-6.2-sol`. Elija un modelo habitual de la lista de sugerencias del campo o escriba cualquier otro nombre. Si se deja vacío, se usa el modelo predeterminado integrado. |
| **Clave de API** | La clave de API del proveedor. Es **solo de escritura**, igual que la contraseña SMTP: una vez guardada, el campo aparece vacío con un marcador «Guardado», y guardar con el campo vacío conserva la clave almacenada. Si se deja vacío y no hay ninguna guardada, se usa la clave definida en el entorno del servidor para ese proveedor. |
| **Quién configura el LLM de los Tenants nuevos** | La opción con la que empieza **Quién configura el LLM** en un tenant al crearlo: **Predeterminado del sistema**, **Lo configura un superadministrador** o **Lo configura el administrador del tenant**, como en la [página del tenant](./users-and-groups.md#tenant-llm). Se aplica a todo tenant nuevo, también al creado mediante el [registro](../getting-started/sign-up.md), y no cambia ningún tenant existente. |

Un cambio llega a una ejecución la próxima vez que responde su agente; no hace falta reiniciar. Igual que los ajustes de correo, ambos campos también pueden fijarse desde el entorno del servidor, que se vuelve a aplicar en cada arranque y sobrescribe lo escrito aquí (consulta [LLM](../operations/configuration.md#llm)). La configuración de un proveedor se explica en [Configuración del LLM](../getting-started/llm-configuration.md).

## CAPTCHA de registro {#captcha}

Un superadministrador puede exigir a los visitantes completar un CAPTCHA antes de crear una cuenta mediante el [registro](../getting-started/sign-up.md). Una instalación nueva empieza con **Proveedor de CAPTCHA** establecido en **Ninguno** (deshabilitado).

| Campo | Para qué sirve |
|---|---|
| **Proveedor de CAPTCHA** | Elige **Ninguno**, **Cloudflare Turnstile**, **hCaptcha** o **Google Cloud reCAPTCHA Enterprise**. |
| **Clave del sitio** | Clave pública que se muestra en el widget de la pantalla de registro. Es obligatoria cuando se selecciona un proveedor. |
| **Clave secreta** / **Clave de API** | Aparece como **Clave secreta** para **Cloudflare Turnstile** y **hCaptcha**, y como **Clave de API** (una clave de API de Google Cloud con permiso para reCAPTCHA Enterprise) para **Google Cloud reCAPTCHA Enterprise**. Es de **solo escritura**, igual que la contraseña SMTP: una vez guardada, el campo aparece vacío con el texto de ejemplo «Guardado: déjalo vacío para conservarlo», y guardar con el campo vacío conserva la clave almacenada. |
| **ID de proyecto de Google Cloud** | Solo aparece para **Google Cloud reCAPTCHA Enterprise**. Es el ID de proyecto de Google Cloud propietario de la clave del sitio (obligatorio). |
| **Tipo de clave** | Solo aparece para **Google Cloud reCAPTCHA Enterprise**. Elige **Casilla de verificación** (los visitantes completan un desafío interactivo de casilla de verificación) o **Basada en puntuación** (las solicitudes se puntúan en silencio de 0.0 a 1.0). |
| **Puntuación mínima** | Solo aparece para **Google Cloud reCAPTCHA Enterprise** cuando **Tipo de clave** es **Basada en puntuación**. Puntuación de 0 a 1 necesaria para pasar la verificación (predeterminada: 0.5). |

- Al cambiar directamente de un proveedor activo a otro es necesario introducir una nueva **Clave secreta** o **Clave de API**, para no reutilizar la credencial del proveedor anterior.
- Al guardar con **Proveedor de CAPTCHA** en **Ninguno** también se borra la **Clave secreta** o **Clave de API** almacenada, por lo que hay que volver a introducirla para reactivar el CAPTCHA.
- **Borrar configuración de CAPTCHA** pide confirmación, restablece **Proveedor de CAPTCHA** a **Ninguno**, borra la **Clave del sitio**, la **Clave secreta** / **Clave de API** y el **ID de proyecto de Google Cloud** almacenados, y restablece **Tipo de clave** a **Casilla de verificación** y **Puntuación mínima** a 0.5.
- Igual que los ajustes de correo y de LLM, todos estos campos también se pueden definir desde el entorno del servidor, que se vuelve a aplicar en cada arranque y sobrescribe lo escrito aquí; consulta [CAPTCHA](../operations/configuration.md#captcha).

## Comprobar la configuración {#checking-the-configuration}

**Enviar correo de prueba** entrega un mensaje de prueba fijo con la configuración *guardada*, de modo que un error de configuración se detecta de inmediato y no la próxima vez que un flujo de trabajo genere una notificación.

1. Guarda primero la configuración: la prueba usa lo que está almacenado, no lo que hay en pantalla.
2. Haz clic en **Enviar correo de prueba**.
3. Revisa tu propia bandeja de entrada. El destinatario es siempre la dirección del superadministrador que ha iniciado sesión y no se puede cambiar por otra.

Un fallo del relé se muestra como un error en la página; el motivo subyacente queda registrado en el servidor.
