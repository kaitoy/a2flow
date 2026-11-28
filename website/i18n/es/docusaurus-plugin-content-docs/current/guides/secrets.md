---
title: Secretos
sidebar_position: 9
---

# Secretos

Un secreto es un **conjunto con nombre de entradas de clave y valor**, con la misma forma que usa el [motor KV de HashiCorp Vault](https://developer.hashicorp.com/vault/docs/secrets/kv/kv-v2), en el que una ruta contiene un mapa de claves a valores. Las credenciales que van juntas, como un ID de clave de acceso de AWS y su clave de acceso secreta, se guardan en un solo secreto como dos entradas, y no en dos secretos separados.

Abre **Secretos** en la barra lateral de administración para gestionarlos. Cada registro tiene un **Nombre**, una **Descripción** opcional, sus [etiquetas](./tags.md) y un tipo.

## Dónde se usa un secreto {#where-a-secret-is-used}

![Diagrama de flujo que muestra cómo se hace referencia a una entrada de un secreto: en los encabezados y las variables de entorno de un servidor MCP, como contraseña de autenticación del repositorio de una skill de agente, como secreto de cliente del inicio de sesión único de un tenant o como clave de API del LLM de un tenant.](./img/secrets-usage.svg#gh-light-mode-only)
![Diagrama de flujo que muestra cómo se hace referencia a una entrada de un secreto: en los encabezados y las variables de entorno de un servidor MCP, como contraseña de autenticación del repositorio de una skill de agente, como secreto de cliente del inicio de sesión único de un tenant o como clave de API del LLM de un tenant.](./img/secrets-usage-dark.svg#gh-dark-mode-only)

- **[Servidores MCP](./mcp-servers.md)**: cualquier valor de encabezado o de variable de entorno puede incluir `${secret:name/key}`, que se expande al conectar.
- **[Skills de agente](./agent-skills.md)**: la **Contraseña de autenticación** de una skill es una referencia a una entrada, que se elige en listas desplegables en lugar de escribirse.
- **[Inicio de sesión único](./single-sign-on.md)**: en **Configuración de administrador**, el **Secreto de cliente** puede leerse de una entrada; elige **Usar un secreto**.
- **[El LLM del tenant](./users-and-groups.md#tenant-llm)**: la **Clave de API** que el administrador de un tenant configura en **Configuración de administrador** puede leerse de una entrada de la misma forma.

Una entrada concreta siempre se indica como **`name/key`**. La clave es obligatoria aunque el secreto contenga una sola entrada, porque un nombre solo identifica un mapa, no un valor; por eso, un `${secret:name}` sin clave no se resuelve, en lugar de pasarse como una cadena literal.

## Los dos tipos {#the-two-types}

| | **Local (cifrado)** | **HashiCorp Vault** |
|---|---|---|
| **Qué se almacena** | Las propias entradas, con cada valor cifrado | Solo una referencia a KV v2: **Montaje de Vault** y **Ruta de Vault** |
| **De dónde salen los valores** | Del almacén cifrado | Se leen directamente de Vault cada vez que se resuelven |
| **Qué muestra la página de detalle** | Todas las claves almacenadas, con el valor en blanco | El montaje y la ruta |
| **Cómo se edita una entrada** | Deja el valor en blanco para conservarlo, vuelve a escribirlo para sustituirlo o quita la fila para eliminar la entrada | En Vault |

Los valores **nunca se devuelven** en ninguno de los dos tipos, ni como texto sin cifrar ni como texto cifrado; por eso la página de detalle del tipo local muestra las claves con los valores en blanco. Lo único que se puede leer son las claves, de modo que un selector puede listarlas: en un secreto local proceden del mapa almacenado y en un secreto de Vault se leen de Vault en ese momento.

Un secreto de Vault se lee del Vault de **su propio tenant**, que el administrador del tenant conecta en [Configuración de administrador](./users-and-groups.md#tenant-vault). Un tenant que no tenga ninguno lee del [Vault global](./system-settings.md#global-vault) con una [credencial propia](./users-and-groups.md#global-vault-credential), cuyas políticas de Vault deciden qué puede leer. Sin ninguno de los dos, los secretos de tipo Vault no se pueden resolver. La clave con la que se cifran los secretos locales se configura una sola vez; consulta la [referencia de configuración](../operations/configuration.md#secret-management).

Solo un **Administrador** puede crear, editar, etiquetar o eliminar un secreto de HashiCorp Vault. Un secreto de Vault se lee con la credencial de Vault del propio tenant, así que quien elige su ruta lee todo lo que esa credencial alcanza, incluida la ruta de otro secreto que una [etiqueta de control de acceso](./tags.md#access-control-tags) le oculta. Un **Desarrollador** sigue creando y editando secretos locales: en su formulario el tipo aparece como **Local (cifrado)**, con una nota que indica que solo un Administrador puede registrar un secreto de Vault. Un Desarrollador ve los secretos de Vault en modo de solo lectura y puede seguir usándolos en una referencia.

## Cambiar el nombre y eliminar {#renaming-and-deleting}

Los secretos se referencian **por nombre** y se resuelven en el momento de usarlos. Cambiar el nombre de un secreto al que algo sigue haciendo referencia, o eliminarlo, no falla al editar: el que falla es el siguiente uso, que indica el nombre del secreto que no ha encontrado. Una [skill de agente](./agent-skills.md) cuya referencia ha quedado obsoleta anota el motivo en su propio registro la próxima vez que se actualiza desde el repositorio.

Eso sí, al guardar una referencia se comprueba. Cuando guardas un servidor MCP cuyos encabezados o variables de entorno mencionan un secreto, usas **Ejecución de prueba** en un script, guardas la **Contraseña de autenticación** de una skill o eliges un secreto para el secreto de cliente o la clave de API del LLM en **Configuración de administrador**, el secreto debe existir y debes poder abrirlo. Un secreto que tienes oculto por una [etiqueta de control de acceso](./tags.md#access-control-tags) se rechaza exactamente igual que uno que no existe. Lo mismo ocurre cuando editas un registro que ya hace referencia a un secreto así, aunque solo cambies otro campo.
