# schemas

JSON Schema del contrato común entre el agente, `mcp-dominio`, `mcp-tia` y `mcp-logix`.
Es la única fuente para Python y C#. Los ejemplos validados van en `fixtures/`.

| Esquema | Uso |
|---|---|
| `io_request` | Solicitud que produce el modelo y confirma el ingeniero; entrada de `mcp-dominio` |
| `project_model` | Modelo neutral del proyecto; lo produce `mcp-dominio` y lo consumen `mcp-tia` y `mcp-logix` |
| `plc_error` | Formato común de errores |
| `create_project.input` / `.output` | Herramienta `create_project` de los dos servidores de plataforma |
| `compile_project.input` / `.output` | Herramienta `compile_project` de los dos servidores de plataforma |
| `ladder_block` | Bloque Ladder neutral (C5); lo escribe el modelo y lo consumen el verificador, el simulador y los traductores a SimaticML y L5X |
| `import_block.input` / `.output` | Herramienta `import_block`: crea o reemplaza un FB (TIA) o AOI (Logix) a partir de un `ladder_block` |
| `list_blocks.input` / `.output` | Herramienta `list_blocks`: bloques, rutinas y AOI del proyecto |
| `add_block_call.input` / `.output` | Herramienta `add_block_call`: agrega la red o el escalón con la llamada y crea la instancia |
| `open_project_copy.input` / `.output` | Herramienta `open_project_copy`: copia un proyecto existente del ingeniero a la carpeta de trabajo y abre la copia; el original nunca se abre ni se modifica |
| `read_project.input` / `.output` | Herramienta `read_project` (C2): controlador, módulos, tags y bloques con su interfaz, sin lógica. Usa los nombres de `project_model` (`catalog_ref`, `firmware`, `ip`, `slot`) para comparar lo leído con lo creado |
| `export_block.input` / `.output` | Herramienta `export_block` (C2): la lógica de un bloque, red por red. Cada red sale `converted` (con su red del Ladder neutral), `unsupported` (con el motivo y el texto del fabricante) o `empty` |
| `ladder_edit` | Propuesta de edición de un bloque existente (C4): el `ladder_block` editado completo y las redes que el modelo declara haber cambiado, agregado o quitado. La escribe el modelo; el código compara el bloque leído con el propuesto |
| `replace_network.input` / `.output` | Herramienta `replace_network` (C4): reemplaza una sola red (TIA) o escalón (Logix) de un bloque por una red del Ladder neutral; las demás no se tocan |
| `update_tags.input` / `.output` | Herramienta `update_tags` (C5): da a los tags del controlador un nombre nuevo, un comentario o ambos. Lo que la plataforma no puede escribir vuelve en `not_updated` con su instrucción manual: Studio 5000 no renombra un tag por su SDK |
| `close_project.input` / `.output` | Herramienta `close_project`: guarda y cierra el proyecto que el servidor tiene abierto, para que el ingeniero pueda abrirlo en el software de ingeniería; la sesión sigue y la siguiente llamada lo vuelve a abrir |
| `ladder_test` | Caso de prueba funcional de un `ladder_block`: pasos en tiempo virtual con entradas y valores esperados; lo ejecuta `simulate_ladder_block` de `mcp-dominio` |

`fixtures/<esquema>/valid/*.json` son instancias; `fixtures/<esquema>/invalid/*.json` son
`{"expected_path", "instance"}`, con la ruta del campo que el validador debe señalar. Los tests de
contrato las recorren desde Python (`schemas/tests/`, paquete `plc_contract`) y desde C#
(`PlcMcp.Common.Tests/ContractTests.cs`).

## Lectura (`read_project` y `export_block`)

Forma fijada con lo medido en TIA Portal V20 y Studio 5000 V38:

- **Los tipos de dato son texto**, como los nombra la plataforma (`Bool`, `BOOL`, `"ON_OFF"`,
  `TON_TIME`). Un tipo fuera del Ladder neutral no se convierte ni se rechaza: se devuelve su nombre.
- **Tags:** `address` es la dirección lógica en TIA Portal (`%I0.0`) y el destino del alias en
  Studio 5000 (`Local:1:I.Data.0`); `scope` es `controller` o el nombre del programa. El tipo de un
  alias de Studio 5000 viene vacío. `kind`, `slot` y `channel` del modelo de C1 no se devuelven: la
  plataforma no los guarda.
- **Módulos:** solo los que tienen número de artículo propio. Las E/S integradas de una CPU compacta
  no son módulos. `controller.ip` es `null` cuando el proyecto no tiene IP.
- **Interfaz de un bloque:** `null` en programas y rutinas de Studio 5000 y cuando no se pudo leer;
  en ese caso `note` dice por qué (en TIA Portal un bloque que no compila no se puede exportar).
- **`export_block.networks`:** una entrada por red (TIA Portal, desde 1) o escalón (Studio 5000,
  desde 0). `converted` exige `network` y no admite `reason` ni `source`; `unsupported` exige `reason`
  y `source` y no admite `network`; `empty` es una red sin instrucciones. Un bloque que no es Ladder
  (SCL, ST, FBD) es una sola entrada `unsupported` con su texto.
- **`export_block.block`:** el `ladder_block` completo solo cuando todas las redes no vacías se
  convirtieron y la interfaz cabe en el modelo; si no, `null`. Nunca se aproxima una red.
- **Diferencia de plataforma:** `export_block.input.program` (opcional) es el programa de la rutina,
  solo en Studio 5000; `read_project.output.blocks[].program` lo devuelve.

## Ladder neutral (`ladder_block`)

Un bloque tiene `name`, `description`, `interface` (`inputs`, `outputs`, `statics`) y `networks`. Cada
red es una **serie de condiciones** (`conditions`) que alimenta una o más **salidas** (`outputs`).

- **Sin recursión.** La salida estructurada del modelo no admite esquemas recursivos, así que las
  ramas en paralelo (`OR`) se anidan como máximo **dos niveles**; el esquema no usa `$ref` ni `$defs`.
- **Tipos:** `BOOL`, `INT`, `DINT`, `REAL`, `TIME` (milisegundos) y, solo en `statics`, `TIMER` y
  `COUNTER` (una variable por cada temporizador o contador).
- **Condiciones — grupo base:** `NO`, `NC`, `OR`, `EQ`, `NE`, `GT`, `GE`, `LT`, `LE`.
  **Grupo amplio:** `P` y `N` (flancos, con su bit de memoria).
- **Salidas — grupo base:** `COIL`, `SET`, `RESET`, `TON`, `TOF`, `CTU`, `CTD`.
  **Grupo amplio:** `ADD`, `SUB`, `MUL`, `DIV`, `MOVE`.
- `fixtures/ladder_block/valid/todas_las_instrucciones.json` usa las 23 instrucciones; es la que las pruebas de
  plataforma importan y compilan en TIA Portal y Studio 5000.
- **Temporizadores y contadores** son salidas de la red. Su estado se lee en otra condición como
  `<instancia>.Q`, y su valor como `<instancia>.ET` (ms) o `<instancia>.CV`. El preajuste es una
  constante. `CTU` lleva `reset` (pone la cuenta en 0) y `CTD` usa el mismo campo como carga (pone la
  cuenta en el preajuste).
- **Operandos:** nombre de variable, miembro de una instancia o literal numérico, como texto. Lo
  que el esquema no puede comprobar (operandos declarados, tipos por instrucción, una instancia por
  instrucción) lo comprueba `verify_ladder_block` de `mcp-dominio`.
- El orden de `inputs` y `outputs` es el orden de los parámetros de la llamada (en Studio 5000 define
  el orden de los operandos del AOI).

## Edición (`ladder_edit` y `replace_network`)

Forma fijada con lo medido en TIA Portal V20 y Studio 5000 V38:

- **Reemplazar un bloque entero no tiene herramienta nueva:** es `import_block` con `overwrite`.
  Medido en las dos plataformas con un bloque ya llamado, también cuando la edición agrega variables
  internas o un temporizador. En TIA Portal hay que compilar antes de volver a leer el bloque.
- **`ladder_edit`:** `changed_networks` y `removed_networks` numeran (desde 1) las redes del bloque
  **leído**; `added_networks`, las del bloque **editado**. Son lo que el modelo declara, no lo que el
  código acepta: `diff_ladder_blocks` de `mcp-dominio` compara los dos bloques y cualquier diferencia
  fuera de lo declarado es un cambio colateral. `block` es `null` cuando `possible` es `false`; la
  regla se expresa con `if`/`then`/`else` y no con `anyOf`, porque con `anyOf` los validadores de
  Python y de C# daban rutas de error distintas.
- **`replace_network.input.index`** es el `index` que devuelve `export_block`: desde 1 en TIA Portal
  y desde 0 en Studio 5000. `network` es una red de `ladder_block`
  (`ladder_block.schema.json#/properties/networks/items`); `program`, como en `export_block`, solo
  en Studio 5000.
- **Ruta de un campo que falta:** el puntero JSON vacío (`""`), la instancia misma, en los dos
  lenguajes.
- El modelo no recibe `ladder_edit` como salida estructurada sino su versión plana
  (`plc_agent.block_format.edit_schema`), por la misma razón que en C5; `to_ladder_edit` la convierte
  al contrato de forma determinista.
