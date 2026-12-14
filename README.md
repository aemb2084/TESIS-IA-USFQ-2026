# TESIS-IA-USFQ-2026

**Chatbot Agéntico basado en el Model Context Protocol para la Generación y Compilación de Programas de PLC en TIA Portal y Studio 5000**

Proyecto de titulación de la Maestría en Inteligencia Artificial, Universidad San Francisco de Quito USFQ.
Autor: Efraín Manosalvas · Director: Roberto Andrade, Ph.D. · Entrega: 1 de diciembre de 2026.

Un chatbot agéntico con su propia consola que, mediante servidores MCP, trabaja con proyectos de PLC en
TIA Portal V20 (Siemens) y Studio 5000 Logix Designer V38 (Rockwell). Tiene cinco capacidades:

| | Capacidad |
|---|---|
| C1 | Crear proyecto desde cero |
| C2 | Leer la estructura del proyecto |
| C3 | Compilar el proyecto con el compilador nativo y devolver errores estructurados |
| C4 | Editar programas existentes, sin cambios colaterales |
| C5 | Crear bloques de función (FB) y AOI e incluirlos en un programa existente |

La contribución central es el ciclo **generar → compilar → leer errores → corregir**.

## Stack

| Componente | Tecnología |
|---|---|
| Agente (bucle con el modelo, cliente MCP, consola) | Python 3.14 · uv · Claude |
| `mcp-dominio` (reglas deterministas, modelo Ladder neutral) | Python · SDK oficial de MCP |
| `mcp-tia` | C# .NET Framework 4.8 · TIA Portal Openness V20 |
| `mcp-logix` | C# .NET 8 · Logix Designer SDK |
| `PlcMcp.Common` (errores, supervisor de sesión) | C# .NET Standard 2.0 |
| Contrato | JSON Schema (`schemas/`) |
| Pruebas | pytest · xUnit · ruff · `dotnet format` |
| Documento | PDF (LaTeX · IEEEtran) |

## Estructura

| Ruta | Contenido |
|---|---|
| `paper/paper.pdf` | Documento de tesis (IEEEtran, español) |
| `agent/` | Agente en Python (paquete `plc_agent`) |
| `servers/dominio/` | `mcp-dominio` en Python (paquete `mcp_dominio`) |
| `servers/common/`, `servers/tia/`, `servers/logix/` | `PlcMcp.Common`, `mcp-tia` y `mcp-logix` en C# (`PlcMcp.slnx`) |
| `schemas/` | Contrato en JSON Schema y sus fixtures |
| `eval/` | Banco de pruebas, arnés de evaluación y resultados de las corridas (`eval/results/`, fuente de los números del documento) |
| `tests/` | Pruebas del repositorio (versiones, búsqueda de claves, marcas de pytest) |
| `scripts/` | `scan_keys.py` (búsqueda de claves) y `allow-openness.ps1` (autorización de Openness) |
| `plc-agent.toml` | Configuración versionada, sin secretos; `plc-agent.local.toml` (sin versionar) la sobrescribe |

## Uso

```bash
dotnet build PlcMcp.slnx     # compila mcp-tia y mcp-logix
uv run plc-agent             # abre la consola del agente
```

El agente necesita `ANTHROPIC_API_KEY` (variable de entorno o `[secrets]` de
`plc-agent.local.toml`, que no se versiona). En la consola se escribe la solicitud en texto libre,
por ejemplo «Siemens, 24 DI, 10 DO, 4 AI, 2 AO, 20 % de reserva»; el agente muestra lo que
entendió, propone el hardware y, tras las dos confirmaciones, crea el proyecto y lo compila con el
ciclo de corrección.

- **Menú, tablas y progreso.** Al iniciar y tras cada solicitud la consola muestra un encabezado
  (versión, modelo, proyecto y carpeta de trabajo; nunca claves) y un menú numerado. Un número fija
  la acción y la consola pide su descripción sin consultar al modelo para clasificarla; cualquier
  otro texto sigue siendo una solicitud en lenguaje natural. El resumen de lo entendido, la
  lectura de un proyecto, los bloques, los errores de compilación y el ciclo de corrección se
  muestran en tablas, y las respuestas del modelo con su formato Markdown. Mientras compila, abre un
  proyecto o espera al modelo, la consola indica el tiempo transcurrido. Con la salida redirigida o
  `NO_COLOR` imprime solo texto, una línea por fila:

  ```text
  Acciones
    1. Crear proyecto
    2. Leer el proyecto
    3. Crear un bloque (FB/AOI)
    4. Editar un bloque
    0. Salir
  Solicitud o pregunta > 1
  ...
  Errores (2)
  ┌─────────────┬───────────────┬─────────────┬──────────┬──────────────────────────────┐
  │ Plataforma  │ Bloque/Rutina │ Red/Escalón │ Tipo     │ Mensaje                      │
  ├─────────────┼───────────────┼─────────────┼──────────┼──────────────────────────────┤
  │ Studio 5000 │ —             │ —           │ Hardware │ El perfil del módulo no está │
  │             │               │             │          │ instalado en Studio 5000.    │
  │ Studio 5000 │ MainRoutine   │ 2           │ Sintaxis │ Operando no definido         │
  └─────────────┴───────────────┴─────────────┴──────────┴──────────────────────────────┘
  ```

- **Qué se puede escribir.** El modelo clasifica cada mensaje y el código hace el resto: un
  proyecto nuevo, un bloque nuevo (FB o AOI), un cambio en un bloque que existe, la lectura de un
  proyecto o de la lógica de un bloque, o una pregunta general (qué hace el agente, cómo pedirle
  algo, conceptos de PLC), que el modelo contesta. La forma de la frase no importa: «lectura»,
  «¿puedes leer el último proyecto?» y «¿qué tiene el proyecto?» son la misma solicitud. Lo que se
  muestra de un proyecto sale siempre de las herramientas, nunca del modelo.
- **Usar un bloque que ya existe para varios equipos.** «Usa el arranque estrella-triángulo en el
  bloque principal para dos bombas, una de soda y otra de ácido» no crea ni edita un bloque:
  agrega en `Main` (TIA Portal) o `MainRoutine` (Studio 5000) una llamada por equipo. Las
  llamadas que ya existen cuentan como los primeros equipos y solo se agregan las que faltan,
  cada una con una instancia que nombra al equipo (`Bomba_Acido`) y conectada a señales que
  ninguna otra llamada usa. Antes de tocar el proyecto la consola muestra la tabla
  `Equipo · Instancia · Estado · Entradas · Salidas` y pide confirmación. No crea ni renombra
  tags, y no renombra la instancia de una llamada existente. La memoria del proyecto guarda
  cada llamada (`calls`); en un proyecto anterior a la versión 0.32.0 las señales en uso se leen
  una vez del texto del bloque principal. Solo se pide en lenguaje natural: el menú no cambia.
- **Nombres y comentarios de los tags de un bloque.** «Crea los comentarios de cada tag asignado
  al bloque» recorre, uno por uno, los tags conectados a las llamadas del bloque: dice a qué
  instancia y parámetro va cada uno (`DI_005 · Bomba_Acido.Marcha · entrada de ...`), propone un
  nombre a partir de ese uso (`Bomba_Acido_Marcha`, Enter lo acepta) y pregunta el comentario.
  Antes del recorrido lista las señales numeradas y deja elegir cuáles nombrar (Enter para
  todas, `1, 3-5` para algunas). `saltar` deja el tag como está y `cancelar` termina y conserva
  lo acordado. Al final muestra la tabla `Tag · Nombre nuevo · Comentario · Conectado a` y pide
  elegir `1` (escribir en el proyecto, herramienta `update_tags`) o `2` (no escribir); un Enter
  no responde esa pregunta. En TIA Portal escribe el nombre y el comentario, y la lógica que
  usa el tag lo sigue; en Studio 5000 escribe la descripción y entrega el nombre como
  instrucción manual, porque su SDK no renombra tags. Después compila. Si el ingeniero no
  confirma, no se escribe nada y se da la instrucción para hacerlo a mano. Lo acordado queda en
  la memoria (`tag_notes`); si un tag se renombra a mano, al pedir leer el proyecto la memoria
  sigue al nombre nuevo (`Memoria actualizada: DI_005 -> Marcha_Bomba_Acido`), y un caso ambiguo
  se informa y no se adivina. En un proyecto cuya llamada solo se conocía por sus señales, el
  agente lee una vez el bloque principal para saber la instancia y el parámetro de cada una.
  Solo se pide en lenguaje natural: el menú no cambia.
- **Una sesión, un proyecto.** Cada ejecución del agente trabaja sobre un solo proyecto: el que
  crea o el primero que abre. La lectura, el cambio y el bloque nuevo trabajan sobre él. Si se pide
  crear otro o se nombra la ruta de otro, el agente no crea ni abre nada, dice a qué proyecto está
  ligada la sesión y pide escribir «salir» y ejecutar el agente de nuevo. Una creación cancelada
  no liga la sesión; la siguiente solicitud de proyecto se lee como una corrección de lo ya
  entendido («usa un S7-1200» conserva las señales).
- **Abrir un proyecto existente.** Se nombra por la ruta completa de su `.ap20` o `.ACD`. Si la
  solicitud necesita un proyecto y la sesión no tiene uno, el agente lo pregunta y ahí basta con
  indicar la carpeta que lo contiene: usa el único `.ap20` o `.ACD` de esa carpeta (sin buscar en
  subcarpetas ni contar los respaldos `*.BAK###.ACD` de Studio 5000) y, si hay varios, los lista
  numerados para elegir uno. Con la respuesta
  vacía ofrece el último de la carpeta de trabajo (`Documents\PLC-Agent`). Un proyecto del
  ingeniero se abre siempre a través de una copia y el original no se modifica. Un proyecto que el
  agente dejó en su carpeta de trabajo con su memoria se abre en su sitio, sin copia: para seguir
  trabajando en una copia otro día hay que nombrar la ruta de la copia, no la del original.
- **Memoria del proyecto.** Junto al proyecto queda `<proyecto>.plc-agent.json`: la descripción
  original, las señales acordadas, los bloques creados o editados, los bloques descritos que
  faltan y los últimos intercambios (`[memory] exchanges` en `plc-agent.toml`). Con ella el agente
  entiende mensajes cortos («crea el bloque del arranque», «crea los bloques que faltan»); si hay
  varios pendientes y no se dice cuál, los lista y pregunta. Solo la escribe la consola; no guarda
  claves ni contraseñas. Si el archivo está dañado o es de otra versión, el agente lo conserva con
  otro nombre y empieza una memoria vacía.
- **El proyecto nuevo no lleva lógica.** El agente crea el hardware y los tags. Si la descripción
  incluye lógica, al terminar dice qué bloques no se crearon y los anota como pendientes: cada uno
  se pide en una solicitud. Antes de confirmar, el resumen nombra las señales que se entendieron
  por tipo, para corregir una antes de aceptar.
- **Abrir el proyecto mientras el agente sigue abierto.** Al terminar cada solicitud el agente guarda
  y cierra el proyecto (`close_project`) y lo dice: desde ese momento se puede abrir en TIA Portal o
  en Studio 5000. La siguiente solicitud lo vuelve a abrir, así que hay que cerrarlo antes en el
  software de ingeniería: TIA Portal no abre un proyecto que otra instancia tiene abierto. Mientras
  una solicitud está en curso el proyecto sigue tomado; los cambios no se ven en vivo.
- **Familia del controlador.** Si la solicitud la nombra, el agente la respeta: «S7-1200» o
  «S7-1500» en Siemens y «ControlLogix» en Rockwell. Sin familia usa S7-1500 o ControlLogix. En un
  S7-1200 (CPU 1214C) todas las señales van en módulos de señal, hasta ocho; las E/S integradas de
  la CPU quedan libres. Otra familia no se sustituye en silencio: el agente pide una disponible.
- **Protección de la CPU en TIA Portal.** Los proyectos se crean **sin protección**: acceso total
  sin contraseña y datos confidenciales sin proteger, que es lo que permite compilar un proyecto
  nuevo. El ingeniero la activa a mano en «Protección y seguridad» si la necesita. Como opción, con
  `PLC_TIA_CPU_PASSWORD` definida el agente protege la CPU con esa contraseña; si TIA Portal la
  rechaza por su política de contraseñas, el proyecto queda sin protección y el agente lo informa.

TIA Portal pide autorizar el acceso de `PlcMcp.Tia.exe` por Openness la primera vez **y cada vez
que el ejecutable se recompila**; hay que elegir «Sí a todos». Para dejar corridas sin atender,
el autor puede registrar el ejecutable después de compilar, desde una consola de administrador:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/allow-openness.ps1
```

## Pruebas

Requisitos: uv, Python 3.14, SDK de .NET 10, TIA Portal V20 con Openness y Studio 5000 V38 con el
Logix Designer SDK (las DLL de los fabricantes se referencian desde su carpeta de instalación;
`TIA_OPENNESS_DIR` y `LOGIX_SDK_DIR` permiten cambiarla).

```bash
uv run pytest -q                 # agente, mcp-dominio y repositorio
dotnet test PlcMcp.slnx          # PlcMcp.Common, mcp-tia y mcp-logix
uv run ruff check .              # estilo del código Python
```

Las pruebas que necesitan el software de ingeniería o el modelo se excluyen por defecto y se
corren a mano en un equipo con ese software:

```bash
uv run pytest -m platform
dotnet test PlcMcp.slnx -p:VSTestTestCaseFilter="Category=Platform"
```

## Licencia

Apache License 2.0 (`LICENSE`).
