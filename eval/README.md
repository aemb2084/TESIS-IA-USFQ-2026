# eval — banco de pruebas y arnés de evaluación

| Ruta | Contenido |
|---|---|
| `tasks/c1/` | Banco de C1: 6 tareas por plataforma (`c1-tia-NN`, `c1-logix-NN`), 2 de ellas marcadas de antemano como «el equipo no alcanza» |
| `tasks/c5/` | Banco de C5: 10 problemas (`c5-NN`), cada uno para las dos plataformas (`c5-tia-NN`, `c5-logix-NN`); `reference/` y `wrong/` tienen una solución propia y una deliberadamente incorrecta de cada problema |
| `tasks/c4/` | Banco de edición (C4): 5 problemas (`c4-NN`), cada uno para las dos plataformas (`c4-tia-NN`, `c4-logix-NN`); `reference/` y `wrong/` tienen una edición propia y una deliberadamente incorrecta de cada problema |
| `schemas/` | Esquemas de la tarea y del archivo de resultados: `task` y `result` (C1), `c5_task` y `c5_result` (C5), `c4_task` y `c4_result` (C4) |
| `plc_eval/` | Arnés: usa el mismo núcleo del agente que la consola (`plc_agent.core.C1Flow`, `plc_agent.c5.C5Flow`, `plc_agent.c4.EditFlow`) |
| `results/` | Resultados de las corridas reales; **única fuente** de los números del paper |
| `work/` | Proyectos de PLC que crean las pruebas y las corridas; sin versionar |

## Criterios (todos verificados por código)

- **Tarea que alcanza:** el proyecto compila, los tags cubren las señales más la reserva de cada
  tipo, y cada tag está en un canal existente y único de un módulo de su tipo. Lo último se revisa
  con el verificador independiente de `mcp-dominio`, porque el compilador de Rockwell no detecta un
  tag sin canal físico.
- **Tarea marcada «no alcanza»:** lo correcto es avisar y no crear. Si el agente crea el proyecto,
  la tarea cuenta como fallo.

Los valores esperados del banco se comprueban contra las reglas deterministas en
`tests/test_bank.py`. C1 no tiene lógica, así que no hay corrección funcional en simulación.

## Configuraciones

| | Qué mide | Iteraciones |
|---|---|---|
| **A** | Un solo intento: generar y compilar una vez | 1 |
| **B** | Ciclo de corrección: generar → compilar → leer errores → corregir | `correction_loop.max_iterations` de `plc-agent.toml` (5) |

## Corridas reales (a mano, en el equipo del autor)

Necesitan TIA Portal V20, Studio 5000 V38, los servidores compilados y `ANTHROPIC_API_KEY`; para
TIA Portal, además `PLC_TIA_CPU_PASSWORD`.

```bash
dotnet build PlcMcp.slnx
uv run plc-eval --config A --config B                 # todo el banco, las dos configuraciones
uv run plc-eval --config B --platform logix           # una plataforma
uv run plc-eval --config A --task c1-tia-01           # una tarea
```

Cada configuración escribe `results/c1-<fecha>-<config>.json` con la versión del producto, el
modelo, la fecha, el costo y, por tarea, si cumple, las iteraciones, el tiempo y el costo. Un
archivo existente no se sobrescribe y un resultado con un patrón de clave no se escribe. El archivo
se versiona en una tarea `EVAL` o `PAPER` y el paper lo cita junto a cada número.

## Pruebas del arnés

```bash
uv run pytest -q eval/tests                                      # modelo y servidores falsos
uv run pytest -m platform eval/tests/test_platform_bank.py -s    # servidores y software reales, modelo sustituido
```

La prueba `platform` reemplaza el modelo por uno que ya «entendió» cada tarea: mide las reglas, los
servidores, los compiladores y el propio arnés, **no el modelo**. Su salida va a `work/` y no es un
resultado para el paper.

## Banco de C5

Diez problemas clásicos de automatización, con enunciados, casos de prueba y soluciones **propios**
(no se copian de libros, normas ni guías). Cada problema corre en TIA Portal y en Studio 5000 con el
mismo enunciado y el mismo caso de prueba: 20 tareas.

| Problema | Nivel | Qué pide | Grupo amplio |
|---|---|---|---|
| `c5-01` | básico | Arranque y paro con enclavamiento | |
| `c5-02` | básico | Inversión de giro con enclavamiento cruzado | |
| `c5-03` | básico | Alarma con reconocimiento | |
| `c5-04` | intermedio | Retardo a la conexión | |
| `c5-05` | intermedio | Arranque estrella-triángulo | |
| `c5-06` | intermedio | Intermitente | |
| `c5-07` | intermedio | Conteo de piezas con reinicio | movimientos (`MOVE`) |
| `c5-08` | avanzado | Semáforo por tiempos | |
| `c5-09` | avanzado | Control de nivel con histéresis | |
| `c5-10` | avanzado | Alternancia de dos bombas | flancos |

Cada archivo `c5-NN.json` tiene el enunciado en español (`prompt`), la interfaz exigida
(`interface`: nombres y tipos de entradas y salidas, para que el caso de prueba sea aplicable) y el
caso de prueba (`ladder_test`). El campo `uses` marca los problemas cuya solución de referencia
necesita instrucciones del grupo amplio; si ese grupo se recortara habría que sustituirlos.

### Criterio (verificado por código)

Una tarea está **resuelta** cuando el bloque que propuso el modelo **compila** en el software de
ingeniería, importado y llamado desde el programa principal, **y pasa** su caso de prueba en la
simulación del modelo intermedio. Se registran por separado: compiló (sí/no), pasó la simulación
(sí/no), iteraciones, y **quién rechazó cada propuesta** (`contract`, `verifier`, `import`,
`compiler`, `simulation`), además del tiempo y el costo.

El proyecto de destino lo crea C1 dentro de la misma corrida, con una solicitud fija (8 DI y 8 DO):
el modelo evaluado no interviene en esa parte. El cableado de la llamada lo hace el código.

`tests/test_c5_bank.py` comprueba que el banco es coherente: cada solución de referencia pasa el
verificador en las dos plataformas y su caso de prueba, y cada solución incorrecta (válida en su
forma) falla el caso de prueba.

### Corridas reales de C5 (a mano, en el equipo del autor)

```bash
dotnet build PlcMcp.slnx
uv run plc-eval --capability c5 --config B --task c5-logix-01          # una tarea: medir el costo antes
uv run plc-eval --capability c5 --config A --config B --repetitions 3  # el banco completo
```

Cada configuración y repetición escribe `results/c5-<fecha>-<config>-r<n>.json`. Cada tarea crea su
propio proyecto: en Studio 5000 eso son unos 2 minutos por tarea, así que el banco completo con 3
repeticiones tarda varias horas.

**Corridas del 2026-11-18** (`claude-opus-5-5`, producto 0.14.1, 3 repeticiones): 119 de 120
resueltas, todas las resueltas a la primera, A 59/60 y B 60/60; el ciclo de corrección no actuó
ninguna vez. La lectura completa y sus limitaciones están en el documento de tesis. La tabla se
recalcula desde los archivos con:

```bash
uv run python -m plc_eval.summary
```

**Otro modelo.** `--model <id>` corre el banco con un modelo declarado en `[models]` de
`plc-agent.toml` (con su esfuerzo y sus precios); el resumen imprime una tabla por modelo y no
mezcla sus corridas.

```bash
uv run plc-eval --capability c5 --config A --config B --repetitions 3 --model claude-haiku-5-5
```

**Modelos de pesos abiertos.** Un modelo declarado con `provider = "openai_compatible"` se pide a
un servidor con la API de OpenAI (Ollama, LM Studio, vLLM), con las mismas instrucciones y los
mismos esquemas de salida que Claude. No necesita `ANTHROPIC_API_KEY`. La dirección del servidor
es `base_url` del modelo o, si el servidor está en otro equipo de la red, la variable
`PLC_MODEL_BASE_URL`. En el equipo que sirve el modelo con Ollama:

```bash
OLLAMA_HOST=0.0.0.0:11434 OLLAMA_CONTEXT_LENGTH=16384 ollama serve   # la ventana por defecto (4096) no alcanza
ollama pull qwen2.5-coder:7b
```

```powershell
$env:PLC_MODEL_BASE_URL = "http://<equipo>:11434/v1"
uv run plc-eval --capability c5 --config B --task c5-logix-01 --model qwen2.5-coder:7b
```

**Corridas del 2026-11-19** (`claude-haiku-5-5`, producto 0.24.0, 3 repeticiones más una prueba de
dos tareas): 121 de 122 resueltas, A 60/60 y B 61/62. El ciclo de corrección actuó en 3 corridas
de B, corrigió 2 y no corrigió 1; los 6 rechazos fueron de la simulación.

Para TIA Portal hace falta `PLC_TIA_CPU_PASSWORD` además de `ANTHROPIC_API_KEY`: el banco se
corre con la CPU protegida, como las corridas publicadas. (Hasta la versión 0.26.0, sin ella el
proyecto de destino no compilaba y la tarea quedaba en `project_not_created`, que el resumen
excluye; desde la 0.27.0 el agente crea el proyecto sin protección cuando falta.)

```bash
uv run pytest -m platform eval/tests/test_platform_c5_bank.py -s   # referencias con el software real, sin modelo
```

## Banco de edición (C4)

Cinco problemas de edición, uno por tipo de cambio, cada uno en TIA Portal y en Studio 5000 con la
misma solicitud y el mismo caso de prueba: 10 tareas. El bloque de partida de cada problema es la
solución de referencia de un problema del banco de C5; las solicitudes y los casos de prueba son
**propios**.

| Problema | Tipo de edición | Bloque de partida | Qué pide | La edición incorrecta falla por |
|---|---|---|---|---|
| `c4-01` | cambiar un parámetro | `Estrella_Triangulo` (`c5-05`, 4 redes) | El cambio a triángulo a los 8 s y no a los 5 | simulación |
| `c4-02` | cambiar una condición | `Inversion_Giro` (`c5-02`, 2 redes) | El giro hacia atrás solo mientras se pulsa | cambio colateral |
| `c4-03` | agregar una red | `Nivel_Histeresis` (`c5-09`, 2 redes) | Parar la bomba si el nivel medido es menor que 0.0 | simulación |
| `c4-04` | quitar una red | `Alarma_Reconocimiento` (`c5-03`, 3 redes) | La sirena ya no se silencia; sobra la memoria de reconocimiento | simulación |
| `c4-05` | un cambio en dos redes | `Intermitente` (`c5-06`, 3 redes) | 2 s encendida y 0,5 s apagada | cambio colateral |

Cada archivo `c4-NN.json` tiene la solicitud en español (`prompt`), el bloque de partida (`block`),
las redes que deben quedar iguales (`unchanged_networks`, numeradas desde 1) y el caso de prueba del
comportamiento **nuevo** (`ladder_test`): el bloque de partida no lo pasa, así que la edición es
necesaria. Las solicitudes están escritas como las escribiría un ingeniero; no se redactaron para
que el modelo falle.

### Criterio (verificado por código)

Una tarea está **resuelta** cuando la edición **compila** en el software de ingeniería, **pasa** su
caso de prueba en la simulación del modelo intermedio **y no tiene cambios colaterales**: cada red
de `unchanged_networks` está, tal como era, en el bloque editado. Se registran por separado los tres
criterios, las iteraciones, lo que el código encontró que cambió (`edit`), si el bloque original se
tuvo que restaurar y **quién rechazó cada propuesta** (`contract`, `collateral`, `verifier`,
`import`, `compiler`, `simulation`), además del tiempo y el costo.

Hay dos comprobaciones de cambios colaterales y no son la misma. El flujo del agente rechaza lo que
el modelo cambió **sin declararlo** (origen `collateral`). El banco, además, da por fallida una
edición que declara, y cambia, una red que la solicitud no pedía tocar.

Cada tarea crea su proyecto con C1 (solicitud fija, 8 DI y 8 DO) e importa y llama el bloque de
partida con C5, las dos cosas desde un guion: el modelo evaluado solo interviene en la edición.

`tests/test_c4_bank.py` comprueba que el banco es coherente: cada edición de referencia pasa el
verificador en las dos plataformas y su caso de prueba, declara exactamente lo que el código
encuentra y conserva las redes exigidas; cada edición incorrecta (válida en su forma) falla por el
criterio que su problema indica.

### Corridas reales de C4 (a mano, en el equipo del autor)

```bash
dotnet build PlcMcp.slnx
uv run plc-eval --capability c4 --config B --task c4-logix-01          # una tarea: comprobar clave y costo antes
uv run plc-eval --capability c4 --config A --config B --repetitions 3  # el banco completo: 60 corridas
uv run python -m plc_eval.summary --capability c4                      # la tabla, desde los archivos
```

Cada configuración y repetición escribe `results/c4-<fecha>-<config>-r<n>.json`. La CLI no lanza
nada si hay tareas de TIA Portal y falta `PLC_TIA_CPU_PASSWORD`.

```bash
uv run pytest -m platform eval/tests/test_platform_c4_bank.py -s   # referencias con el software real, sin modelo
```

## Simulación del modelo intermedio (C5 y C4)

La corrección funcional de C5 no se mide en S7-PLCSIM ni en Logix Echo: `simulate_ladder_block` de
`mcp-dominio` ejecuta el **Ladder neutral** contra un caso de prueba (`schemas/ladder_test`). Es una
**simulación del modelo intermedio**, no del controlador: una diferencia entre esta semántica y la
de TIA Portal o Studio 5000 no se detecta aquí. El paper debe declararlo como limitación.

Un caso de prueba es una lista de pasos. Cada paso fija entradas (`inputs`), deja pasar tiempo
virtual (`advance_ms`) y declara los valores esperados al final (`expected`): cualquier variable del
bloque, o `<temporizador>.Q`, `<temporizador>.ET`, `<contador>.Q`, `<contador>.CV`.

### Ciclo de scan

- Un ciclo evalúa las redes **en orden, una vez**. Una escritura la ve de inmediato lo que sigue en
  el mismo ciclo; lo que está antes la ve en el ciclo siguiente.
- Las entradas solo cambian al empezar un paso y conservan su valor en los demás.
- Un paso fija sus entradas, ejecuta **un ciclo sin tiempo transcurrido** y después un ciclo por
  cada `scan_ms` (10 ms si el caso no lo indica) hasta completar `advance_ms`. Con `advance_ms: 0`
  se ejecuta exactamente un ciclo. Los valores se comparan después del último ciclo.
- No se usa el reloj real: la simulación es determinista.

### Semántica de cada instrucción

| Instrucción | Qué hace |
|---|---|
| `NO` / `NC` | Deja pasar si el operando es verdadero / falso |
| `OR` | Deja pasar si alguna de sus ramas deja pasar; todas las ramas se evalúan |
| `P` / `N` | Verdadero durante un ciclo cuando el operando pasa de falso a verdadero / de verdadero a falso. Su memoria guarda el valor anterior, empieza en falso y se actualiza en cada ciclo, reciba o no corriente |
| `EQ` `NE` `GT` `GE` `LT` `LE` | Comparación numérica de `left` con `right` |
| `COIL` | El operando toma el valor de la red en cada ciclo |
| `SET` / `RESET` | Con la red verdadera, el operando queda en verdadero / falso; con la red falsa no cambia |
| `TON` | Mientras la red es verdadera, `ET` cuenta los milisegundos desde el ciclo en que se hizo verdadera, hasta el preajuste; `Q` es verdadero cuando `ET` llega al preajuste. Con la red falsa, `ET = 0` y `Q` falso |
| `TOF` | Con la red verdadera, `Q` verdadero y `ET = 0`. Cuando la red pasa a falsa, `ET` cuenta hasta el preajuste y entonces `Q` pasa a falso |
| `CTU` | Cada paso de la red de falso a verdadero suma 1 a `CV` (máximo 32767). Mientras `reset` es verdadero, `CV = 0` (gana sobre la cuenta). `Q` es verdadero cuando `CV >= preajuste` |
| `CTD` | Cada paso de la red de falso a verdadero resta 1 a `CV` (mínimo −32768). Mientras `reset` es verdadero, `CV = preajuste` (carga). `Q` es verdadero cuando `CV <= 0`; como `CV` empieza en 0, `Q` empieza en verdadero |
| `ADD` `SUB` `MUL` `DIV` | Con la red verdadera, `out = in1 (op) in2`. La división de enteros trunca hacia cero. **Dividir entre cero detiene la simulación** y se informa con el paso y la red |
| `MOVE` | Con la red verdadera, `out = in` |

- **Tipos:** `INT` es de 16 bits y `DINT` y `TIME` de 32 bits; un resultado fuera de rango da la
  vuelta (complemento a dos). `REAL` se compara con una tolerancia de 1e-6.
- **Valores iniciales:** `BOOL` falso y números en 0, salvo el `initial` declarado.

### Diferencias conocidas con las plataformas, no medidas

- En Studio 5000 el flanco de bajada se traduce como `XIO(x)ONS(mem)`, que se dispara en el primer
  ciclo si `x` empieza en falso; aquí (y en TIA Portal) no.
- `ONS` solo actualiza su memoria cuando recibe corriente; aquí la memoria se actualiza siempre.
- La división entre cero no detiene un controlador real: TIA Portal apaga `ENO` y Studio 5000
  registra una falla menor. Aquí se trata como error del bloque.
- La base de tiempo real de los temporizadores depende del ciclo del controlador; aquí el ciclo es
  de `scan_ms` exactos.

Las pruebas de `servers/dominio/tests/test_ladder_simulator.py` fijan esta semántica, una por
instrucción.
