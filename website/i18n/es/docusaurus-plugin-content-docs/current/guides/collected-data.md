---
title: Datos recopilados
sidebar_position: 5
---

# Datos recopilados

Un flujo de trabajo puede recopilar datos con una forma fija y guardarlos como registros que puedes consultar entre ejecuciones: por ejemplo, todas las instancias EC2 solicitadas, con quién las aprobó y cuál fue el resultado.

1. Un Desarrollador o un Administrador registra un **esquema de datos**, los campos que tiene un registro.
2. En el diseño de un flujo de trabajo, se asigna el esquema a las tareas que recopilan esos datos.
3. Cuando el flujo de trabajo se ejecuta, esas personas rellenan los formularios en el chat de la ejecución. Lo que envían se comprueba con el esquema y se guarda. Otros valores, como el ID de una instancia o la hora de la solicitud, [se rellenan solos](#values-nobody-types).
4. **Datos recopilados** muestra los registros, una fila por ejecución.

## Registrar un esquema de datos {#registering-a-data-schema}

Abre **Esquemas de datos** en la barra lateral de administración, haz clic en **+ Añadir esquema**, ponle un nombre y añade sus campos.

| Para cada campo | |
|---|---|
| **Etiqueta** | Lo que ven las personas, como nombre de columna y en los formularios |
| **Clave** | El nombre del campo dentro del esquema: letras minúsculas, dígitos y guiones bajos, empezando por una letra. Los valores se guardan con ella, así que cambiarla después deja atrás los valores ya recopilados |
| **Origen del valor** | **Una persona, en un formulario**; **El resultado de una herramienta**; u **Hora de envío**. Consulta [Valores que nadie escribe](#values-nobody-types) |
| **Tipo** | **Texto**, **Número**, **Sí / No**, **Fecha** u **Opción** entre las que enumeres. El resultado de una herramienta también puede ser **Fecha y hora** |
| **Obligatorio** | Si el formulario puede enviarse, o la tarea completarse, sin él. Una casilla de **Sí / No** sin marcar cuenta como No |

Mientras una plantilla de tarea, la versión publicada de un flujo de trabajo o una ejecución sin terminar use el esquema, sus campos solo admiten cambios que no les afecten. Cualquier otro cambio se rechaza con un error al guardar.

| | |
|---|---|
| **Se puede cambiar** | El nombre y la descripción del esquema; las etiquetas y el orden de los campos; más opciones para un campo **Opción**; hacer opcional un campo **Obligatorio**; campos nuevos que no sean **Obligatorios** y campos nuevos de **Hora de envío** |
| **No se puede cambiar** | La **Clave**, el **Tipo** y el **Origen del valor** de un campo; quitar un campo o una opción; hacer **Obligatorio** un campo; campos nuevos **Obligatorios** y campos nuevos de **Sí / No** que rellene una persona |

Una tarea que recopila todos los campos recopila el nuevo de inmediato. Una tarea con campos marcados lo hace cuando lo marcas en la plantilla de tarea y vuelves a publicar el flujo de trabajo. Para cualquier otro cambio, registra otro esquema y asígnalo a las tareas. Los valores ya recopilados no cambian. No se puede eliminar un esquema que use una plantilla de tarea, la versión publicada de un flujo de trabajo, una ejecución o un registro.

:::warning
No recopiles contraseñas, claves ni otros secretos de esta forma. Los valores se guardan y se muestran tal como se introdujeron. Usa [Secretos](./secrets.md) para las credenciales.
:::

## Hacer que una tarea recopile datos {#having-a-task-collect-data}

Dile al agente de diseño qué recopilar y de quién, al generar el flujo de trabajo o en su [sesión de diseño](./workflows.md#adjusting-the-task-templates); conoce los esquemas registrados. A mano, elige el esquema en **Datos que recopilar** en una plantilla de tarea y marca los campos que recopila esa tarea. Si no marcas ninguno, la tarea los recopila todos.

Varias tareas pueden compartir un esquema. Entonces completan **juntas un único registro**, cada una con sus propios campos:

| Tarea | Quién rellena su formulario | Campos |
|---|---|---|
| Solicitar una instancia | La persona que inició la ejecución | Nombre de host, Tamaño |
| Comentar la solicitud | Un aprobador | Comentario |
| Informar del resultado | La persona que hizo el trabajo | ID de instancia |

Un comentario introducido así es independiente de la [aprobación](./approvals.md): la decisión se sigue tomando con los botones propios de la aprobación. Un flujo de trabajo también puede usar varios esquemas; cada ejecución guarda entonces un registro para cada uno.

## Valores que nadie escribe {#values-nobody-types}

| Origen del valor | Qué ocurre | Asigna el campo a |
|---|---|---|
| **El resultado de una herramienta** | Cuando la tarea ha llamado a su herramienta MCP, el valor se copia de la respuesta: por ejemplo, el ID de la instancia iniciada. El agente solo señala dónde está el valor y no puede cambiarlo. Solo cuenta la última llamada hecha para esa tarea, y tiene que haber salido bien | Una tarea que use la herramienta |
| **Hora de envío** | Se registra la hora en que se envía el formulario de la tarea o, en una tarea sin formulario, en que se registra el resultado de su herramienta. Si la tarea no tiene ninguno de los dos, es la hora en que se completó | La tarea cuyo momento interesa, como la solicitud o el comentario del aprobador |

Una tarea cuyos campos proceden todos de una herramienta no pregunta nada a nadie. No puede completarse mientras falte un valor **Obligatorio**. La herramienta debe responder con el propio valor o con un JSON que lo contenga; un valor en medio de una frase no se puede copiar.

## Cuando se ejecuta el flujo de trabajo {#when-the-workflow-runs}

El formulario aparece en el chat de la ejecución como cualquier otro, dirigido a la persona que inició la ejecución o a [otra persona](./workflow-executions.md#input-requests).

| | |
|---|---|
| **Un valor no se ajusta al esquema** | El envío se rechaza con un mensaje que nombra el campo, y el formulario sigue abierto para corregirlo |
| **El formulario no se ha enviado** | La tarea no puede completarse. Sí puede fallar u omitirse |
| **El formulario de la misma tarea se envía otra vez** | Los valores nuevos sustituyen a los anteriores de esa tarea. Los campos de otras tareas se quedan como están |

## Consultar los registros {#browsing-the-records}

Abre **Datos recopilados** en la barra lateral de administración y elige un **Esquema de datos**. Cada uno de sus campos es una columna, y un guion marca el que nadie ha rellenado todavía, de modo que una ejecución en curso se ve hasta donde ha llegado.

- Busca en una columna de texto, o elige un valor de una columna de opción, en el menú del encabezado de la columna.
- Las acciones de la fila abren el registro o el chat de la ejecución. El registro dice quién introdujo cada valor, o de qué herramienta procede, cuándo y en qué tarea.

Ves los registros de las ejecuciones que ves en [Ejecuciones de flujos de trabajo](./workflow-executions.md): un Administrador, los de todas; el resto, los de las ejecuciones que iniciaron, que aprueban o en las que se les pidió información. Las ejecuciones de prueba de un borrador no se incluyen. Al eliminar una ejecución se eliminan sus registros.
