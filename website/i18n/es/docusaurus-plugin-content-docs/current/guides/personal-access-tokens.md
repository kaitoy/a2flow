---
title: Personal Access Tokens (PAT)
sidebar_position: 4
---

# Personal Access Tokens (PAT)

Un **Personal Access Token (PAT)** permite que un programa (un job de CI, un script, otro sistema) llame a la API de A2Flow como un usuario, sin iniciar sesión. El programa envía el token en la cabecera `X-A2FLOW-ACCESS-TOKEN` de cada solicitud. La propia API se describe en **Documentación de la API**, al pie de la barra lateral de administración.

## Qué puede hacer un token {#what-a-token-may-do}

Una solicitud hecha con un token solo prospera si las tres comprobaciones la permiten:

| Comprobación | La decide |
|---|---|
| **Ámbitos** | El token. Para cada recurso, **Ninguno**, **Lectura** o **Escritura**. **Escritura** incluye **Lectura**; un recurso que se deja en **Ninguno** se rechaza. |
| **Roles** | El usuario del token, por sus propios roles y los de sus grupos; consulta [Roles y autorización](../concepts/authorization.md). Un token nunca hace más de lo que podría hacer su usuario. |
| **Etiquetas de control de acceso** | Los grupos del usuario del token. Un registro con una [etiqueta de control de acceso](./tags.md#access-control-tags) que los grupos del usuario no tienen no se encuentra. |

```mermaid
flowchart LR
  R[Solicitud con un token] --> S{¿Dentro de los ámbitos del token?}
  S -- no --> X[Rechazada]
  S -- sí --> U{¿Permitida por los roles del usuario?}
  U -- no --> X
  U -- sí --> T[Se ejecuta como el usuario,<br/>viendo lo que permiten las etiquetas de sus grupos]
```

**Lectura** cubre las solicitudes que solo obtienen datos; **Escritura** cubre todo lo demás. Algunas consultas se envían como un cambio y no como una obtención, así que necesitan **Escritura**; por ejemplo, resolver nombres de usuario. Un token nunca puede gestionar tokens ni abrir el perfil, el inicio de sesión o la suplantación de su usuario: eso queda para un navegador con la sesión iniciada.

Todo lo que el token crea o cambia queda registrado como hecho por su usuario.

## Quién emite tokens {#who-issues-tokens}

| Quién | Dónde | Tokens de quién |
|---|---|---|
| Un Administrador | La sección **Personal Access Tokens (PAT)** de la página de detalle de un usuario en **Usuarios** | Cualquier usuario del tenant salvo otro Administrador, a quien solo un Superadministrador puede emitirle un token: un token actúa como su usuario, así que es la misma regla que la [suplantación](../concepts/impersonation.md) |
| Un Administrador | **Personal Access Tokens** en la barra lateral de administración | Lista y revoca todos los tokens del tenant |
| Cualquier usuario | La tarjeta **Personal Access Tokens (PAT)** en **Perfil** | Los suyos; solo puede emitirlos mientras el tenant [lo permita](#letting-members-issue-their-own) |

Un usuario que aún debe cambiar una contraseña establecida por un administrador también puede emitir y usar tokens.

## Emitir un token {#issuing-a-token}

1. Abre la página de detalle del usuario en **Usuarios**, o **Perfil** para un token propio.
2. En la sección **Personal Access Tokens (PAT)**, haz clic en **Emitir token**.
3. Rellena el diálogo:

   | Campo | Notas |
   |---|---|
   | **Nombre** | Para qué sirve el token, por ejemplo el job que lo usa. |
   | **Caduca** | El último día en que funciona el token. Marca **Sin caducidad** para un token que no caduca nunca. |
   | **Ámbitos** | Una fila por recurso, con el nombre que tiene en la API: elige **Ninguno**, **Lectura** o **Escritura**. Hay que conceder al menos uno. |

4. Haz clic en **Emitir token**.
5. Copia el token del diálogo que se abre. **Se muestra esta única vez y nunca más.** Si se pierde, revócalo y emite uno nuevo.

Todos los tokens empiezan por `a2fpat_`. La lista muestra ese prefijo y unos caracteres más, para distinguirlos sin el token en sí, junto con cuándo caduca cada uno y cuándo se usó por última vez.

## Revocar un token {#revoking-a-token}

Haz clic en **Revocar** (✕) en la fila del token y confirma. Los programas que lo usan dejan de funcionar de inmediato.

Un token también deja de funcionar cuando:

- llega a su fecha de caducidad;
- su usuario se deshabilita; vuelve a funcionar si el usuario se habilita de nuevo;
- su usuario se elimina; el token se elimina con él;
- su tenant se deshabilita.

## Permitir que los miembros emitan los suyos {#letting-members-issue-their-own}

De forma predeterminada solo un administrador emite tokens. Para que todos los miembros del tenant puedan emitir tokens para sí mismos desde **Perfil**:

1. Abre **Configuración de administrador** en la barra lateral de administración (se necesita el rol Administrador).
2. Marca **Permitir que los miembros emitan sus propios Personal Access Tokens (PAT)** y guarda.

Un Superadministrador encuentra la misma casilla en la página de detalle de un tenant en **Tenants**. Desmarcarla solo detiene los tokens nuevos: los que los miembros ya emitieron siguen funcionando hasta que caduquen o se revoquen.

:::caution

Un token se autentica sin contraseña ni código de [autenticación en dos pasos](./users-and-groups.md#two-factor-authentication). Dale solo los ámbitos que el programa necesita y una fecha de caducidad, y guárdalo en un almacén de secretos y no en el código.

:::

## Cuentas de servicio {#service-accounts}

Una **cuenta de servicio** es un usuario que no puede iniciar sesión en absoluto y solo actúa mediante tokens: un buen propietario para el token que usa un programa, ya que no depende de una persona que podría marcharse.

1. Abre **Usuarios** y haz clic en **+ Añadir usuario**.
2. Marca **Cuenta de servicio**. El campo **Contraseña** desaparece.
3. Rellena el resto y dale a la cuenta los roles que necesita el programa, directamente o mediante [grupos de usuarios](./users-and-groups.md#user-groups).
4. Guarda y emite un token desde la página de detalle de la cuenta.

Una cuenta de servicio no tiene contraseña ni autenticación en dos pasos, no puede ser Superadministrador y lleva una insignia **Cuenta de servicio** en su página de detalle. Si una cuenta es de servicio se decide al crearla y no se puede cambiar. El inicio de sesión único nunca vincula a una persona con una cuenta de servicio, aunque tenga el mismo correo electrónico.
