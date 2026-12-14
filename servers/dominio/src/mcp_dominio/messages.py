"""Message catalog of mcp-dominio: every text the engineer reads, in Spanish.

The rest of the package never writes a literal message; it formats one of these.
"""

PLATFORM_NAMES = {"tia": "TIA Portal", "logix": "Studio 5000"}

KIND_NAMES = {
    "DI": "entradas digitales",
    "DO": "salidas digitales",
    "AI": "entradas analógicas",
    "AO": "salidas analógicas",
}

# Controller families, written as the manufacturer does.
FAMILY_NAMES = {"s7-1500": "S7-1500", "s7-1200": "S7-1200", "controllogix": "ControlLogix"}

INVALID_REQUEST = "La solicitud no cumple el contrato: {path}: {detail}"
REASON_KIND = "{required} {kind_name} ({signals} + {reserve} de reserva): {count} × {ref}"
REASON_FITS = (
    "{parts}. Controlador {cpu} en el chasis {rack}: {used} de {available} ranuras de E/S."
)
REASON_DOES_NOT_FIT = (
    "El equipo no alcanza: se requieren {required} ranuras de E/S y el chasis más grande de la "
    "tabla ({rack}) tiene {available}."
)
REASON_UNSUPPORTED = (
    "La tabla de hardware no tiene un módulo medido para: {kinds}. No se propone un equipo."
)

REASON_UNKNOWN_FAMILY = (
    "La tabla de hardware no tiene la familia {family} para {platform}. Familias disponibles: "
    "{families}. No se propone un equipo."
)
# A CPU with integrated I/O and no separate chassis: its signal modules go next to it.
REASON_FITS_COMPACT = (
    "{parts}. Controlador {cpu}: {used} de {available} ranuras de módulos de señal. Las E/S "
    "integradas de la CPU quedan libres: todas las señales van en módulos de señal."
)

ISSUE_UNKNOWN_HARDWARE = "{ref} no está en la tabla de hardware de la plataforma."
ISSUE_FAMILY_MISMATCH = "{ref} no es de la familia del controlador ({family})."
ISSUE_SLOT_OUT_OF_RANGE = "La ranura {slot} no es una ranura de E/S del chasis ({first} a {last})."
ISSUE_DUPLICATE_SLOT = "La ranura {slot} tiene más de un módulo."
ISSUE_CHANNELS_MISMATCH = "{ref} tiene {expected} canales, no {found}."
ISSUE_NO_MODULE = "El tag {tag} apunta a la ranura {slot}, que no tiene módulo."
ISSUE_KIND_MISMATCH = "El tag {tag} es {tag_kind} y el módulo de la ranura {slot} es {module_kind}."
ISSUE_CHANNEL_OUT_OF_RANGE = (
    "El tag {tag} usa el canal {channel} y el módulo de la ranura {slot} tiene {channels} canales."
)
ISSUE_DUPLICATE_CHANNEL = "El canal {channel} de la ranura {slot} tiene más de un tag ({tag})."
ISSUE_DUPLICATE_TAG = "El nombre de tag {tag} está repetido."

# --- Neutral Ladder block (C5) ---------------------------------------------------------------

LADDER_NUMERIC = "numérico (INT, DINT, REAL o TIME)"
LADDER_LITERAL = "un literal"

LADDER_UNKNOWN_PLATFORM = "La plataforma «{platform}» no existe; use tia o logix."
LADDER_CONTRACT = "El bloque no cumple el contrato: {path}: {detail}"
LADDER_UNDECLARED = "El operando «{operand}» no está declarado en la interfaz del bloque."
LADDER_NO_MEMBER = "«{operand}» no existe: «{name}» es {type}."
LADDER_TYPE = "{instruction} necesita un operando {expected} y «{operand}» es {found}."
LADDER_ONLY_LITERALS = (
    "{instruction} solo tiene literales; al menos un operando debe ser una variable."
)
LADDER_DECIMAL_LITERAL = (
    "{instruction}: el literal «{operand}» tiene decimales y «{other}» es {type}; "
    "use un literal entero o una variable REAL."
)
LADDER_MIXED = (
    "{instruction} mezcla tipos: «{operand}» es {found} y «{other}» es {type}; "
    "todos los operandos deben ser enteros (INT, DINT), todos REAL o todos TIME."
)
LADDER_EDGE_MEMORY = (
    "{instruction} necesita como memoria una variable interna BOOL propia y «{name}» no lo es."
)
LADDER_SHARED_MEMORY = (
    "La memoria de flanco «{name}» ya la usa otro flanco en la red {network}; cada flanco "
    "necesita la suya."
)
LADDER_INSTANCE_TYPE = (
    "{instruction} necesita una variable interna de tipo {expected} y «{name}» no lo es."
)
LADDER_SHARED_INSTANCE = (
    "La instancia «{name}» ya la usa otra instrucción en la red {network}; cada temporizador y "
    "cada contador necesita la suya."
)
LADDER_INSTANCE_SECTION = "«{name}» es un temporizador o contador y debe ser una variable interna."
LADDER_INPUT_WRITTEN = "«{name}» es una entrada del bloque y {instruction} la escribe."
LADDER_OUTPUT_NOT_WRITTEN = "Ninguna red escribe la salida «{name}»."
LADDER_RESERVED = "«{name}» es una palabra reservada de {platform_name}; use otro nombre."
LADDER_DUPLICATE_NAME = "El nombre «{name}» está repetido en la interfaz."
LADDER_NAME_OF_BLOCK = "La variable «{name}» se llama igual que el bloque."
LADDER_INITIAL = "El valor inicial {value} no corresponde a «{name}», que es {type}."
LADDER_UNUSED = "La variable «{name}» está declarada y no se usa."
LADDER_COIL_TWICE = (
    "La bobina «{name}» también se escribe en la red {network}; solo la última tiene efecto."
)

# --- Simulation of the neutral Ladder block (C5) --------------------------------------------

SIM_TEST_CONTRACT = "El caso de prueba no cumple el contrato: {path}: {detail}"
SIM_BLOCK_NOT_VALID = "El bloque no pasa la verificación y no se simula: {detail}"
SIM_NOT_AN_INPUT = (
    "Paso {step}: «{name}» no es una entrada del bloque; un caso de prueba solo fija entradas."
)
SIM_UNKNOWN_VARIABLE = (
    "Paso {step}: el bloque no tiene una variable «{name}» que se pueda comparar."
)
SIM_WRONG_VALUE = "Paso {step}: el valor de «{name}» no corresponde a su tipo {type}."
SIM_DIVISION_BY_ZERO = "División entre cero en la red {network}."
