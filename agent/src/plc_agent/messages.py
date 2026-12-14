"""Message catalog of the agent: every text the engineer reads, in Spanish.

Short, direct sentences; the domain terms are always the same (proyecto, controlador, módulo,
tag, compilar). The rest of the package formats these; it never writes a literal message.
"""

WELCOME = (
    "Agente de proyectos de PLC {version}. Describa el proyecto nuevo, el bloque que necesita "
    "o el cambio en un bloque que ya existe; pida ver un proyecto o la lógica de un bloque, o "
    "haga una pregunta. Cada sesión trabaja sobre un solo proyecto. Escriba «salir» para terminar."
)
GOODBYE = "Sesión terminada."
ASK_REQUEST = "Solicitud o pregunta"

# --- The request: what it asks for and the project it is about ------------------------------

# What the model is told the agent did with an earlier request of the session.
HISTORY_FLOWS = {
    "create_project": "(el agente atendió la solicitud de un proyecto nuevo)",
    "create_block": "(el agente atendió la solicitud de un bloque nuevo)",
    "read": "(el agente mostró lo que se pidió leer)",
    "edit": "(el agente atendió la solicitud de cambio)",
    "call_block": "(el agente atendió la solicitud de llamar un bloque que ya existe)",
    "label_tags": "(el agente acordó con el ingeniero nombres y comentarios de tags)",
}
CHAT_EMPTY = (
    "No entendí la solicitud. Dígalo de otra forma: un proyecto nuevo, un bloque, un cambio, "
    "una lectura o una pregunta."
)
ROUTE_UNKNOWN_INTENT = "clasificó la solicitud como «{intent}», que no es una opción"
# The servers keep the project open between calls; it is saved and closed when a request ends.
PROJECT_RELEASED = "Proyecto guardado y cerrado: ya puede abrirlo en {platform} ({path})."
USE_LAST_PROJECT = (
    "No hay un proyecto abierto en esta sesión. El último de la carpeta de trabajo es {path} "
    "({platform}). ¿Lo uso?"
)


# --- One session, one project, and its memory -----------------------------------------------

SESSION_BOUND = (
    "Esta sesión trabaja sobre el proyecto {name} ({path}). Para crear o abrir otro proyecto "
    "escriba «salir» y ejecute el agente de nuevo."
)
ASK_PROJECT_PATH = (
    "Indique la carpeta del proyecto o la ruta de su archivo (.ap20 o .ACD); deje vacío para "
    "usar el último de la carpeta de trabajo"
)
ASK_PROJECT_PATH_AGAIN = (
    "Indique la carpeta del proyecto o la ruta de su archivo (.ap20 o .ACD); deje vacío para "
    "cancelar"
)
PATH_NOT_FOUND = "No existe la carpeta ni el archivo {path}."
# The engineer named a folder: the project is the one found directly inside it.
PROJECT_FOUND_IN_FOLDER = "Proyecto encontrado en la carpeta: {path} ({platform})."
FOLDER_WITHOUT_PROJECT = (
    "En la carpeta {path} no hay un proyecto de TIA Portal V20 (.ap20) ni de Studio 5000 V38 "
    "(.ACD)."
)
PROJECTS_IN_FOLDER = "Hay {count} proyectos en la carpeta {path}:"
PROJECT_OPTION = "{name} · {platform}"
ASK_PROJECT_CHOICE = "¿Cuál abro? Escriba su número (vacío para cancelar)"
PROJECT_NOT_CHOSEN = "No se eligió un proyecto."
PATH_NOT_A_PROJECT = (
    "{path} no es un proyecto: se espera un archivo .ap20 de TIA Portal V20 o .ACD de "
    "Studio 5000 V38."
)
NO_PROJECT_IN_WORK_FOLDER = (
    "No hay ningún proyecto en la carpeta de trabajo. Solicitud cancelada: cree un proyecto o "
    "indique la ruta de uno existente."
)
NO_PROJECT_GIVEN = "Solicitud cancelada: no se indicó un proyecto."
OPENED_IN_PLACE = "Proyecto creado por el agente: se abre en su sitio, sin copia ({path})."
MEMORY_CREATED = "Memoria del proyecto creada: {path}"
MEMORY_LOADED = "Memoria del proyecto cargada: {path}"
MEMORY_DAMAGED = (
    "La memoria del proyecto no se pudo leer: no es válida o es de otra versión del agente. Se "
    "conservó como {kept} y se empieza una memoria vacía."
)
MEMORY_NOT_SAVED = "No se pudo guardar la memoria del proyecto en {path}: {detail}"
# What replaces a secret the engineer typed, in the memory file.
MEMORY_REDACTED = "[oculto]"
LOGIC_NOT_CREATED = (
    "El proyecto se creó sin lógica: el agente crea el hardware y los tags. Estos bloques "
    "descritos no se crearon:"
)
LOGIC_NOT_CREATED_ITEM = "  - {name}"
LOGIC_HOW_TO_ASK = (
    "Pida cada uno en una solicitud, por ejemplo: «crea el bloque {name}». Quedan anotados como "
    "pendientes en la memoria del proyecto."
)
PENDING_HEADER = "Hay {count} bloques pendientes:"
ASK_PENDING = "¿Cuál creo? Escriba su número (vacío para cancelar)"

KIND_NAMES = {"DI": "DI", "DO": "DO", "AI": "AI", "AO": "AO"}

# Controller families, written as the manufacturer does.
FAMILY_NAMES = {"s7-1500": "S7-1500", "s7-1200": "S7-1200", "controllogix": "ControlLogix"}
# The platform of the summary when the engineer named the controller family.
PLATFORM_WITH_FAMILY = "{platform} (controlador {family})"

REQUEST_SUMMARY = (
    "Entendí: proyecto «{name}» en {platform}; {di} DI, {do} DO, {ai} AI, {ao} AO; "
    "reserva de {reserve} %."
)
# The summary as a panel (TESIS-TASK-CONSOLA-INTERACTIVA); its plain text is REQUEST_SUMMARY.
REQUEST_PANEL_TITLE = "Solicitud entendida"
REQUEST_FIELD_PROJECT = "Proyecto"
REQUEST_FIELD_PLATFORM = "Plataforma"
REQUEST_FIELD_SIGNALS = "Señales"
REQUEST_FIELD_RESERVE = "Reserva"
REQUEST_FIELD_DESCRIPTION = "Descripción"
REQUEST_SIGNAL_COUNTS = "{di} DI · {do} DO · {ai} AI · {ao} AO"
REQUEST_RESERVE = "{reserve} %"
# The signals that were understood, one per row; only when the interpretation names them.
REQUEST_SIGNALS_TITLE = "Señales entendidas:"
REQUEST_SIGNAL_COLUMNS = ("Tipo", "#", "Nombre")
REQUEST_SIGNAL_ROW = "  {kind} {number}: {name}"
REQUEST_UNNAMED = "sin nombre"
REQUEST_SIGNALS_MISMATCH = (
    "  {kind}: el detalle nombra {listed} y el total es {count}: revise antes de aceptar."
)
REQUEST_TO_CONFIRM_TITLE = "Por confirmar:"
CONFIRM_REQUEST = "¿Es correcto?"
ASK_CORRECTION = "Indique qué corregir (o deje vacío para cancelar)"
REQUEST_MISSING = "Falta un dato para crear el proyecto: {missing}."
REQUEST_INVALID = "La solicitud no es válida: {path}: {detail}"
CANCELLED = "Solicitud cancelada. No se creó nada."

HARDWARE_PROPOSAL = "Hardware propuesto: {reason}"
CONFIRM_HARDWARE = "¿Acepta este hardware?"
DOES_NOT_FIT = (
    "El equipo no alcanza: se requieren {required} ranuras de E/S y hay {available} disponibles. "
    "No se creó el proyecto."
)
UNSUPPORTED = "No se puede proponer un equipo: {reason}"

CREATING = "Creando el proyecto en {platform}"
COMPILING = "Compilando el proyecto"
CONNECTED = "Sesión lista con {platform}"
PROJECT_CREATED = "Proyecto creado: {path}"
NOT_CREATED_HEADER = "La plataforma no creó {count} elemento(s). Hágalo a mano:"
NOT_CREATED_ITEM = "  - {item}: {instruction}"

ITERATION = "Iteración {iteration}/{limit}: {count} {noun}"
ERROR_NOUN_ONE = "error"
ERROR_NOUN_MANY = "errores"
COMPILED = "Compiló en {iterations} {noun}. Proyecto: {path}"
ITERATION_NOUN_ONE = "iteración"
ITERATION_NOUN_MANY = "iteraciones"
NOT_COMPILED = "No compiló: se agotó el límite de {limit} {noun}. Últimos errores:"
NEEDS_ENGINEER = (
    "No compiló y la corrección no depende del agente: requiere una acción del ingeniero. Errores:"
)
PROPOSED_FIX = "Corrección propuesta: {explanation}"
FIX_REJECTED = "La corrección propuesta no pasó la verificación: {detail}"
MODEL_GAVE_UP = "El modelo no propuso una corrección: {explanation}"

TOOL_FAILED = "La herramienta {tool} de {server} falló: {detail}"
MODEL_FAILED = "El modelo de lenguaje no respondió: {detail}"
# Cause of a call the API rejected, by HTTP status; the text of the API follows in quotes.
MODEL_REJECTED_CAUSES = {
    401: "la clave del modelo no es válida",
    403: "la clave no tiene permiso para usar el modelo",
    404: "el modelo configurado no existe",
    429: "se alcanzó el límite de uso de la API",
}
MODEL_UNAVAILABLE_CAUSE = "la API no está disponible"
MODEL_REJECTED_CAUSE = "la API rechazó la solicitud"
MODEL_REJECTED = "{cause} ({status})"
MODEL_REJECTED_WITH_ORIGINAL = "{cause} ({status}): «{original}»"
MODEL_SERVER_UNREACHABLE = "sin conexión con el servidor del modelo ({url})"
MODEL_SERVER_TIMEOUT = "el servidor del modelo ({url}) no respondió a tiempo ({seconds:.0f} s)"
MISSING_MODEL_ADDRESS = (
    "Falta la dirección del servidor del modelo {model}. Defina la variable de entorno "
    "PLC_MODEL_BASE_URL o base_url en la tabla del modelo de plc-agent.local.toml."
)
UNKNOWN_MODEL_PROVIDER = "El proveedor del modelo no se reconoce: {provider}"
MISSING_API_KEY = (
    "Falta la clave del modelo. Defina la variable de entorno ANTHROPIC_API_KEY o la clave "
    "anthropic_api_key en [secrets] de plc-agent.local.toml."
)
YES_ANSWERS = ("s", "si", "sí", "y", "yes")
YES_NO_SUFFIX = " [s/n] "

# --- C5: create a block (FB or AOI) and include it in the program ---------------------------

BLOCK_HEADER = "Bloque {name}: {description}"
BLOCK_INPUTS = "Entradas"
BLOCK_OUTPUTS = "Salidas"
BLOCK_STATICS = "Internas"
# Only characters of the Windows code page (cp1252): a redirected console cannot print arrows.
BLOCK_NETWORK = "  Red {number} · {title}: {conditions} -> {outputs}"
LADDER_AND = " Y "
LADDER_OR = " O "
LADDER_NOT = "NO "
LADDER_RISING = "flanco de subida de "
LADDER_FALLING = "flanco de bajada de "
WIRED_INPUT = "{parameter} <- {operand}"
WIRED_OUTPUT = "{parameter} -> {operand}"
LADDER_ALWAYS = "siempre"
LADDER_TIMER = "{instruction} {instance} {preset} ms"
LADDER_CTU = "CTU {instance} hasta {preset} (reinicio: {reset})"
LADDER_CTD = "CTD {instance} desde {preset} (carga: {reset})"
LADDER_MOVE = "MOVE {source} a {target}"
NOTHING = "nada"

CONFIRM_IMPORT = "¿Importo este bloque en el proyecto?"
CONFIRM_REPLACE = "El bloque {name} ya existe en el proyecto. ¿Lo reemplazo?"
BLOCK_CANCELLED = "Solicitud cancelada. No se importó nada."
IMPORTING = "Importando el bloque en {platform}"
SIMULATING = "Simulando el bloque"
INSTANCE_SUFFIX = "_01"

BLOCK_ITERATION = "Iteración {iteration}/{limit}: {count} {noun} ({source})"
SOURCE_NAMES = {
    "contract": "contrato",
    "verifier": "verificador",
    "import": "importación",
    "compiler": "compilador",
    "simulation": "simulación",
    "collateral": "cambios colaterales",
    "creation": "creación del proyecto",
}
BLOCK_COMPILED = (
    "Compiló en {iterations} {noun}. Bloque {name} importado y llamado desde {target}. "
    "Proyecto: {path}"
)
NOT_CORRECT = (
    "El bloque compiló, pero no pasó la simulación: se agotó el límite de {limit} {noun}. "
    "Últimas diferencias:"
)
SAME_PROPOSAL = (
    "El modelo repitió la misma propuesta; no tiene sentido seguir iterando. Últimos errores:"
)
CANDIDATES_CHOSEN = (
    "Iteración {iteration}: {count} propuestas comparadas; sigue la que llega más lejos ({stage})"
)
CANDIDATE_CLEAN = "sin errores antes de importar"
MODEL_NO_BLOCK = "El modelo no propuso un bloque: {explanation}"
BLOCK_CONTRACT = "El bloque no cumple el contrato: {path}: {detail}"
INTERFACE_REQUIRED = (
    "La interfaz no es la pedida. Entradas y salidas esperadas, en este orden: {expected}. "
    "El bloque tiene: {found}."
)
INTERFACE_CHANGED = (
    "La llamada ya existe en el programa y las entradas y salidas no pueden cambiar. "
    "Deben seguir siendo: {expected}. El bloque tiene: {found}."
)
CALL_ADDED = "Llamada agregada en {target}: {wiring}"
MANUAL_CALL = (
    "El agente no conoce los tags de este proyecto y en Studio 5000 la llamada necesita uno por "
    "cada operando. Agregue la llamada a mano en la rutina que corresponda, con sus tags: {rung}"
)
BLOCK_IMPORTED_ONLY = (
    "Compiló en {iterations} {noun}. Bloque {name} importado; la llamada queda a cargo del "
    "ingeniero. Proyecto: {path}"
)
EXISTING_COPY = "Trabajo sobre una copia del proyecto: {path}. El original no se modifica."
CALL_UNCONNECTED = (
    "Quedaron sin conectar a una señal del proyecto: {names}. Conéctelos a mano en la llamada."
)
NO_FREE_OUTPUT = (
    "El proyecto no tiene una salida digital libre para «{name}» y en Studio 5000 la llamada "
    "necesita un tag para cada salida. Agregue la salida al proyecto y vuelva a pedir el bloque."
)
SIM_DIFFERENCE = "En el paso {step} «{variable}» debía ser {expected} y fue {actual}."
TRUE_TEXT = "verdadero"
FALSE_TEXT = "falso"

# --- C2: read the structure and the logic of a project --------------------------------------
# Only characters of the Windows code page (cp1252), as above.

READ_READING = "Leyendo el proyecto en {platform}"
READ_COMPILING_COPY = "Compilando la copia para poder leer sus bloques"
READ_COPY_NOT_COMPILED = (
    "La copia no compila ({count} {noun}); los bloques con errores se muestran sin interfaz y su "
    "lógica no se puede leer."
)
READ_CONTROLLER = "Controlador {name}: {catalog}, firmware {firmware}, {ip}"
READ_IP = "IP {ip}"
READ_NO_IP = "sin IP"
READ_UNKNOWN = "desconocido"
READ_SECTION = "{noun} ({count}):"
READ_SECTION_EMPTY = "{noun}: ninguno"
READ_MODULES = "Módulos"
READ_TAGS = "Tags"
READ_BLOCKS = "Bloques"
READ_MODULE = "  Ranura {slot}: {catalog} ({name})"
READ_TAG = "  {name}: {detail}"
READ_ALIAS = "alias de {target}"
READ_OF_PROGRAM = " (programa {program})"
# How each platform names its kinds of block.
READ_KIND_TERMS = {
    "tia": {"program": "OB", "function_block": "FB", "function": "FC", "data_block": "DB"},
    "logix": {"program": "Programa", "routine": "Rutina", "aoi": "AOI"},
}
READ_BLOCKS_AVAILABLE = (
    "La solicitud no nombra un bloque de este proyecto. Para ver la lógica, nombre uno de estos "
    "bloques: {names}."
)
READ_LOGIC_HEADER = "Lógica de {block}"
READ_NETWORK = "  {term} {number}{title}: {conditions} -> {outputs}"
READ_NETWORK_TITLE = " · {title}"
READ_NETWORK_EMPTY = "  {term} {number}: vacía"
READ_NETWORK_UNSUPPORTED = "  {term} {number}: no convertible. {reason}"
READ_SOURCE_LINE = "      {line}"
READ_NETWORK_NOUNS = {"tia": ("red", "redes"), "logix": ("escalón", "escalones")}
READ_NOT_CONVERTED = (
    "{count} de {total} {noun} no se {verb} convertir al Ladder neutral; se muestra el texto del "
    "fabricante."
)
READ_COULD_ONE = "pudo"
READ_COULD_MANY = "pudieron"

# --- C4: edit the logic of an existing block ------------------------------------------------
# Only characters of the Windows code page (cp1252), as above.

EDIT_READING = "Leyendo el bloque en {platform}"
EDIT_BLOCK_NOT_NAMED = (
    "No encontré en la solicitud un bloque de este proyecto. Bloques que se pueden editar: "
    "{names}. Bloque principal: {main} (también se puede pedir como «el bloque principal»). "
    "Para usar en el bloque principal un FB o AOI que ya existe, pídalo así: «usa <bloque> en el "
    "bloque principal para dos bombas, una de soda y otra de ácido». Para un bloque nuevo, use "
    "la opción 3 del menú."
)
EDIT_IS_A_CALL = (
    "Eso no cambia la lógica de un bloque: es una llamada a un bloque que ya existe, en {target}. "
    "¿Agrego la llamada?"
)

# --- C5: call a block that exists from the main block, once per equipment -------------------

CALL_PLAN_TITLE = "Llamadas de {block} en {target}"
CALL_PLAN_COLUMNS = ("Equipo", "Instancia", "Estado", "Entradas", "Salidas")
CALL_STATE_EXISTING = "existente"
CALL_STATE_NEW = "nueva"
CALL_CELL_UNCONNECTED = "sin conectar: {names}"
CONFIRM_CALLS = "¿Agrego estas llamadas al proyecto?"
CALLS_CANCELLED = "Solicitud cancelada. No se agregó ninguna llamada."
CALL_BLOCK_NOT_FOUND = (
    "No encontré en el proyecto el FB o AOI que se pide llamar. Bloques que se pueden llamar: "
    "{names}."
)
CALL_CHOOSE_BLOCK = "El proyecto tiene {count} bloques que se pueden llamar"
ASK_CALL_BLOCK = "Número del bloque que se llama"
CALL_NO_INTERFACE = "No se pudo leer la interfaz de {name}. No se agregó ninguna llamada."
CALLS_ALREADY_THERE = (
    "{target} ya tiene {count} llamada(s) de {block}: no se agregó ninguna. Para más equipos, "
    "diga cuántos son y cómo se llaman."
)
CALLS_COMPILED = "Compiló. Llamadas de {block} agregadas en {target}: {count}. Proyecto: {path}"
CALLS_NOT_COMPILED = "Las llamadas se agregaron en {target}, pero el proyecto no compiló."
CALLS_DEDUCED = "Señales que ya usa {target}, leídas del proyecto: {tags}."
CALLS_NOT_READ = (
    "No se pudo leer qué señales usa {target}. Revise a qué señales queda conectada cada llamada."
)
EDIT_KIND_NOT_EDITABLE = "{name} no tiene lógica que se pueda editar."
EDIT_NOT_CONVERTIBLE = (
    "El bloque {name} no se puede editar completo: tiene lógica fuera del Ladder neutral, que el "
    "agente no modifica."
)
MODEL_NO_EDIT = "El modelo no propuso un cambio: {explanation}"
EDIT_CONTRACT = "La propuesta de edición no cumple el contrato: {path}: {detail}"
EDIT_NOTHING_CHANGED = "La propuesta no cambia nada del bloque."
COLLATERAL_CHANGED = (
    "La red {number} cambió y no está entre las redes que la propuesta declara haber cambiado. "
    "Debe quedar igual que en el bloque original."
)
COLLATERAL_REMOVED = (
    "La red {number} del bloque original ya no está y la propuesta no declara haberla quitado."
)
COLLATERAL_ADDED = "La red {number} del bloque propuesto es nueva y la propuesta no la declara."
COLLATERAL_NAME = "El nombre del bloque no puede cambiar: debe seguir siendo {name}."
COLLATERAL_INTERFACE = {
    "added": "«{name}» es una entrada o salida nueva; las entradas y salidas no pueden cambiar.",
    "removed": "Falta la entrada o salida «{name}»; las entradas y salidas no pueden cambiar.",
    "changed": "La entrada o salida «{name}» cambió; las entradas y salidas no pueden cambiar.",
    "moved": "«{name}» cambió de orden; las entradas y salidas conservan su orden.",
}
EDIT_HEADER = "Cambios propuestos en {name}: {explanation}"
EDIT_LOGIC = "{title}: {conditions} -> {outputs}"
EDIT_BEFORE_WORD = ", antes"
EDIT_BEFORE = "  {term} {number}" + EDIT_BEFORE_WORD + "{logic}"
EDIT_AFTER = "  {term} {number}, después{logic}"
EDIT_ADDED = "  {term} {number}, nueva{logic}"
EDIT_REMOVED = "  {term} {number}, se quita{logic}"
EDIT_STATIC = {
    "added": "  Variable interna nueva: {name} {type}",
    "removed": "  Variable interna que se quita: {name} {type}",
    "changed": "  Variable interna que cambia: {name} {type}",
}
EDIT_UNTOUCHED = "  Sin cambios: {count} {noun}."
EDIT_CONFIRM = "¿Aplico estos cambios al bloque {name}?"
EDIT_CANCELLED = "Solicitud cancelada. No se cambió nada."
EDIT_SUMMARY_CHANGED = "cambió {term} {number}"
EDIT_SUMMARY_ADDED = "se agregó {term} {number}"
EDIT_SUMMARY_REMOVED = "se quitó {term} {number}"
EDIT_SUMMARY_STATICS = "variables internas: {names}"
EDIT_APPLIED = (
    "Edición aplicada en {iterations} {noun}. Bloque {name}: {summary}. El proyecto compila y "
    "la lista de bloques no cambió. Proyecto: {path}"
)
EDIT_NOT_CORRECT = (
    "El bloque editado compiló, pero no pasó la simulación: se agotó el límite de {limit} {noun}. "
    "Últimas diferencias:"
)
EDIT_RESTORED = "Se restauró el bloque original {name} y el proyecto compila."
EDIT_NOT_RESTORED = (
    "El bloque original {name} no se pudo restaurar: el proyecto quedó con la última propuesta. "
    "Errores:"
)
EDIT_READ_BACK_DIFFERS = "El bloque {name} leído después de importar no quedó como se propuso."
EDIT_NOT_VERIFIED = (
    "El cambio se importó y compiló, pero el bloque no quedó como se propuso. No se da por "
    "aplicado:"
)
EDIT_BLOCK_LIST_CHANGED = (
    "El cambio se importó y compiló, pero la lista de bloques del proyecto ya no es la misma. "
    "Revise el proyecto antes de usarlo."
)

# One network of a block that cannot be rebuilt whole (an OB, a routine, a block with networks
# outside the neutral Ladder).
EDIT_NETWORK_HEADER = "Cambio propuesto en {term_lower} {number} de {name}: {explanation}"
EDIT_NETWORK_UNTOUCHED = "  Las demás no se tocan, tampoco las que el agente no puede convertir."
EDIT_NETWORKS_OF = "{name} no se puede editar completo. Estas son sus partes:"
EDIT_WHICH_NETWORK = "¿Qué {term_lower} quiere cambiar? Escriba su número (vacío para cancelar)"
EDIT_NETWORK_NOT_EDITABLE = "{term} {number} de {name} no se puede editar: {reason}"
EDIT_NETWORK_EMPTY_REASON = "está vacía; el agente solo cambia lógica que ya existe."
EDIT_NETWORK_UNKNOWN_OPERAND = (
    "«{operand}» no es un tag del proyecto ni una variable del bloque. Use solo estos nombres: "
    "{names}."
)
EDIT_NETWORK_CONTRACT = "La red propuesta no cumple el contrato: {path}: {detail}"
EDIT_NETWORK_SAME = "La red propuesta es igual a la que ya está en el bloque."
EDIT_NETWORK_SUMMARY = "cambió {term} {number}"
EDIT_NETWORK_APPLIED = (
    "Edición aplicada en {iterations} {noun}. Bloque {name}: {summary}. El proyecto compila y "
    "las demás quedaron como estaban. Proyecto: {path}"
)
EDIT_NETWORK_OTHERS_CHANGED = (
    "Después del cambio, {name} no quedó como se esperaba: la red editada u otra distinta no "
    "es la que debía."
)
EDIT_NETWORK_RESTORED = "Se restauró la red original de {name} y el proyecto compila."
EDIT_NETWORK_NOT_RESTORED = (
    "La red original de {name} no se pudo restaurar: el proyecto quedó con la última propuesta. "
    "Errores:"
)


def value_text(value: object) -> str:
    """A value of the simulation as the engineer reads it."""
    if isinstance(value, bool):
        return TRUE_TEXT if value else FALSE_TEXT
    return f"{value:g}" if isinstance(value, float) else str(value)


# --- Views of the console (TESIS-TASK-CONSOLA-INTERACTIVA) ----------------------------------
# Titles and columns of the tables; the plain text of every view keeps the lines above.

# The menu: a number fixes what the request asks for; any other text goes to the model.
MENU_TITLE = "Acciones"
MENU_TITLE_PROJECT = MENU_TITLE + " · proyecto {name} ({platform})"
MENU_CREATE_PROJECT = "Crear proyecto"
MENU_READ = "Leer el proyecto"
MENU_EDIT = "Editar un bloque"
MENU_CREATE_BLOCK = "Crear un bloque (FB/AOI)"
MENU_PENDING = "Bloques pendientes ({count})"
MENU_EXIT = "Salir"
MENU_ASK = {
    "create_project": "Describa el proyecto: plataforma, controlador, señales y reserva",
    "read": "Ruta del proyecto o nombre de un bloque (vacío: la estructura del proyecto)",
    "edit": "Qué bloque cambiar y cómo",
    "create_block": "Describa el bloque que necesita",
}
MENU_NO_OPTION = "La opción {option} no existe. Elija un número del menú o escriba la solicitud."
MENU_PENDING_REQUEST = "Crea el bloque pendiente «{name}»"

# The header of the session; it never shows a key or a password.
SESSION_TITLE = "Sesión"
SESSION_VERSION = "Versión"
SESSION_MODEL = "Modelo"
SESSION_PROJECT = "Proyecto"
SESSION_WORK_DIR = "Carpeta de trabajo"
SESSION_NO_PROJECT = "ninguno"
SESSION_NO_MODEL = "no indicado"
SESSION_PROJECT_VALUE = "{name} ({platform})"

# The progress of an operation and its duration when it ends.
ACTIVITY_DONE = "{text} en {seconds:.0f} s"
ACTIVITY_MODEL = "Esperando al modelo"
ACTIVITIES = {
    "compile_project": ("compiling", "Compilando", "Compilación terminada"),
    "create_project": ("connecting", "Creando el proyecto", "Creación terminada"),
    "open_project_copy": ("connecting", "Abriendo el proyecto", "Apertura terminada"),
    "import_block": ("connecting", "Importando el bloque", "Importación terminada"),
    "update_tags": ("connecting", "Escribiendo los tags", "Escritura de tags terminada"),
    "simulate_ladder_block": ("simulating", "Simulando", "Simulación terminada"),
}

# --- C5: name and comment of the tags wired to the calls of a block --------------------------
# Only characters of the Windows code page (cp1252), as above. What is agreed is written to
# the project only after the engineer confirms; otherwise it is a manual instruction.
TAG_NOTES_TITLE = "Nombres y comentarios de los tags de {block}"
TAG_NOTES_COLUMNS = ("Tag", "Nombre nuevo", "Comentario", "Conectado a")
TAG_HELP = "{tag} · {instance}.{parameter} · {direction} de {block}"
TAG_HELP_DEDUCED = "{tag} · en una llamada de {block} en {target}; parámetro no conocido"
TAG_DIRECTION_INPUT = "entrada"
TAG_DIRECTION_OUTPUT = "salida"
TAG_DIRECTION_UNKNOWN = "parámetro"
TAG_CONNECTED = "{instance}.{parameter}"
TAG_CONNECTED_DEDUCED = "llamada de {block}"
# What the engineer writes instead of an answer.
TAG_SKIP_WORD = "saltar"
TAG_CANCEL_WORD = "cancelar"
ASK_TAG_NAME = "Nombre (Enter para mantener {tag}; «saltar» o «cancelar»)"
# The name the use of the signal gives it (its instance and its pin) is offered first.
ASK_TAG_NAME_SUGGESTED = (
    "Nombre (Enter para {name}; escriba {tag} para mantenerlo; «saltar» o «cancelar»)"
)
ASK_TAG_COMMENT = "Comentario (Enter para dejarlo vacío)"
TAG_NAME_INVALID = (
    "«{name}» no es un nombre válido: empieza con una letra o un guion bajo, solo lleva letras "
    "sin tilde, números y guion bajo, y tiene 40 caracteres como máximo."
)
TAG_NAME_IN_USE = "«{name}» ya es el nombre de otro tag del proyecto o de otro tag acordado."
TAG_NO_COMMENT = "sin comentario"
TAG_NOTE_EARLIER = "Acordado antes: nombre {name}, comentario: {comment}"
TAG_NOTE_NEW = "Nuevo: nombre {name}, comentario: {comment}"
TAG_CONFIRM_REPLACE = "¿Reemplazo lo acordado antes por lo nuevo?"
TAG_NOTE_KEPT = "Se conserva lo acordado antes para {tag}."
TAG_NOTES_NO_CALLS = (
    "{block} no está llamado desde {target}: no hay tags conectados que documentar. Pida "
    "primero la llamada, por ejemplo: «usa {block} en {target} para una bomba»."
)
TAG_NOTES_NO_CALLS_ANY = (
    "El agente no conoce ninguna llamada a un bloque en {target}: no hay tags conectados que "
    "documentar. Pida primero la llamada de un bloque."
)
TAG_NOTES_CHOOSE_BLOCK = "{count} bloques tienen llamadas en {target}"
ASK_TAG_NOTES_BLOCK = "Número del bloque cuyos tags se documentan (vacío para cancelar)"
TAG_NOTES_CANCELLED = "Recorrido cancelado. Se conserva lo acordado hasta aquí."
TAG_NOTES_NONE = "No se acordó ningún nombre ni comentario."
# The signals are chosen before the walk; an empty answer walks them all.
TAG_SELECT_TITLE = "Señales conectadas a {block}"
TAG_SELECT_COLUMNS = ("#", "Tag", "Conectado a", "Nombre propuesto")
ASK_TAG_SELECTION = (
    "Números de las señales que quiere nombrar, p. ej. 1, 3-5 (Enter para todas; «cancelar»)"
)
TAG_SELECTION_INVALID = (
    "«{answer}» no es una selección válida: escriba números del 1 al {count} separados por "
    "comas, o un rango como 3-5."
)
# Writing to the project needs an explicit answer: an Enter is asked again.
TAG_WRITE_TITLE = "Escribir en el proyecto"
TAG_WRITE_YES = "Sí, escribir estos nombres y comentarios en el proyecto"
TAG_WRITE_NO = "No escribir; dar la instrucción para hacerlo a mano"
TAG_CONFIRM_WRITE = "¿Escribo estos nombres y comentarios en el proyecto? Escriba 1 o 2"
TAG_WRITE_NOT_ANSWERED = "No se eligió 1 ni 2: no se escribió nada en el proyecto."
TAG_NOTES_WRITTEN = "Escrito en el proyecto: {renamed} nombre(s) y {commented} comentario(s)."
TAG_NOTES_NOT_WRITTEN = "No se escribió ningún cambio en el proyecto."
TAG_NOT_WRITTEN_TITLE = "Lo que la plataforma no escribió"
TAG_NOTES_COMPILED = "Compiló con los tags actualizados. Proyecto: {path}"
TAG_NOTES_NOT_COMPILED = "El proyecto no compiló después de actualizar los tags."
# When the engineer does not want the agent to write: how to do it by hand.
TAG_NOTES_MANUAL = {
    "tia": (
        "No se escribió nada en el proyecto. Para aplicarlo a mano, abra la tabla de variables "
        "Senales del PLC en TIA Portal y, por cada fila, cambie el Nombre y escriba el "
        "Comentario. Si el tag ya tenía comentario, revíselo antes de reemplazarlo. Después de "
        "cambiar un nombre, compile el proyecto y pida leerlo con el agente para que actualice "
        "su memoria."
    ),
    "logix": (
        "No se escribió nada en el proyecto. Para aplicarlo a mano, abra Controller Tags en "
        "Studio 5000 y, por cada fila, cambie el nombre del tag y escriba la Description. Si el "
        "tag ya tenía descripción, revísela antes de reemplazarla. Después de cambiar un "
        "nombre, verifique el proyecto y pida leerlo con el agente para que actualice su "
        "memoria."
    ),
}
# Reading the project: the memory follows the agreed names the engineer applied by hand.
TAG_RENAMED = "Memoria actualizada: {tag} -> {name}"
TAG_RENAME_NOT_APPLIED = "{tag}: el nombre acordado {name} no está en el proyecto."
TAG_RENAME_AMBIGUOUS = (
    "{tag}: el proyecto tiene {tag} y {name}. No se cambió la memoria; revise cuál es el tag."
)
TAG_RENAME_MISSING = (
    "{tag}: el proyecto no tiene {tag} ni el nombre acordado {name}. No se cambió la memoria."
)

# C1: hardware and what the platform did not create.
HARDWARE_COLUMNS = ("Ranura", "Módulo", "Motivo")
HARDWARE_MODULE_REASON = "{kind}, {channels} canales"
NOT_CREATED_COLUMNS = ("Elemento", "Instrucción manual")

# C2, C4 and C5: the project and its blocks.
READ_CONTROLLER_TITLE = "Controlador"
READ_FIELD_NAME = "Nombre"
READ_FIELD_CATALOG = "Catálogo"
READ_FIELD_FIRMWARE = "Firmware"
READ_FIELD_IP = "IP"
READ_MODULE_COLUMNS = ("Ranura", "Catálogo", "Nombre")
READ_TAG_COLUMNS = ("Nombre", "Tipo", "Detalle")
READ_PROGRAM_COLUMN = "Programa"
READ_BLOCK_COLUMNS = ("Tipo", "Lenguaje", "Detalle")
INTERFACE_TITLE = "Interfaz"
INTERFACE_COLUMNS = ("Sección", "Nombre", "Tipo")
NETWORK_COLUMNS = ("Título", "Condiciones", "Salidas")
READ_EMPTY = "vacía"
READ_UNSUPPORTED_CELL = "no convertible. {reason}"
CALL_COLUMNS = ("Parámetro", "Operando")
EDIT_COLUMNS = ("Cambio", "Lógica")
EDIT_CHANGE_BEFORE = "antes"
EDIT_CHANGE_AFTER = "después"
EDIT_CHANGE_ADDED = "nueva"
EDIT_CHANGE_REMOVED = "se quita"
EDIT_CHANGE_STATIC = "variable interna"

# The correction loop.
ERRORS_TITLE = "Errores ({count})"
ERROR_COLUMNS = ("Plataforma", "Bloque/Rutina", "Red/Escalón", "Tipo", "Mensaje")
CYCLE_TITLE = "Resumen del ciclo de corrección:"
CYCLE_COLUMNS = ("Iteración", "Origen", "Errores")
CYCLE_ROW = "  Iteración {iteration}: {source}, {count} {noun}"
CYCLE_PASSED = "aceptada"
SIM_TITLE = "Diferencias de la simulación"
SIM_COLUMNS = ("Paso", "Variable", "Esperado", "Obtenido")
