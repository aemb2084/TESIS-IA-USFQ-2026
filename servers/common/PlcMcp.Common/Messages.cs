using System.Globalization;

namespace PlcMcp.Common;

/// <summary>
/// Message catalog of the platform servers: every text the engineer reads, in Spanish.
/// The rest of the code never writes a literal message.
/// </summary>
public static class Messages
{
    /// <summary>The product name of a platform, written as the manufacturer does.</summary>
    public static string ProductName(string platform) => platform switch
    {
        Platforms.Tia => "TIA Portal",
        Platforms.Logix => "Studio 5000",
        _ => platform,
    };

    public static string SessionNotOpened(string platform, int attempts, TimeSpan timeout) =>
        Format(
            "No se pudo abrir la sesión con {0} en {1} intentos (límite de {2:0.#} s cada uno). El agente no cierra "
            + "procesos que no lanzó: revise si {0} tiene un proyecto o un diálogo abierto, "
            + "cierre usted las ventanas o procesos de {0} que hayan quedado y vuelva a intentarlo.{3}",
            ProductName(platform),
            attempts,
            timeout.TotalSeconds,
            platform == Platforms.Tia ? OpennessDialogHint : "");

    private const string OpennessDialogHint =
        " Si TIA Portal muestra el diálogo de acceso de Openness para este programa, elija «Sí a todos»: "
        + "lo pide de nuevo cada vez que el ejecutable del servidor se recompila.";

    public static string ProjectAlreadyExists(string path) =>
        Format("Ya existe un proyecto en {0}; no se sobrescribe. Use otro nombre u otra carpeta de trabajo.", path);

    public static string ProjectNotClosed() =>
        "No se pudo guardar y cerrar el proyecto; sigue abierto en el agente.";

    public static string InvalidInput(string detail) =>
        Format("La entrada de la herramienta no cumple el contrato: {0}", detail);

    public static string WrongPlatform(string found, string expected) =>
        Format("El modelo es de la plataforma {0} y este servidor atiende {1}.", found, expected);

    public static string TagWithoutModule(string tag, int slot) =>
        Format("El tag {0} apunta a la ranura {1}, que no tiene módulo.", tag, slot);

    public static string StepFailed(string step) =>
        Format("No se pudo completar el paso «{0}» al crear el proyecto.", step);

    public static string ModuleNotInCatalog(string catalogRef, int slot, IEnumerable<string> tags) =>
        Format(
            "El módulo {0} no está en el catálogo instalado. Instale su perfil o agréguelo a mano en "
            + "la ranura {1}{2}",
            catalogRef,
            slot,
            TagsOf(tags));

    public static string ModuleNotCreated(string catalogRef, int slot, IEnumerable<string> tags) =>
        Format(
            "La plataforma rechazó el módulo {0}. Agréguelo a mano en la ranura {1}{2}",
            catalogRef,
            slot,
            TagsOf(tags));

    public static string ModuleWithoutTemplate(string catalogRef, int slot, IEnumerable<string> tags) =>
        Format(
            "No hay una plantilla de conexión de {0} en los ejemplos instalados de Studio 5000. "
            + "Agréguelo a mano en la ranura {1}{2}",
            catalogRef,
            slot,
            TagsOf(tags));

    public static string TagNotCreated(string tag, int slot, int channel) =>
        Format("Cree a mano el tag {0} en el canal {1} del módulo de la ranura {2}.", tag, channel, slot);

    public static string TagsNotCreated(int count) =>
        Format("No se pudieron crear {0} tags; créelos a mano según la asignación de canales.", count);

    public static string IpNotSet(string ip) =>
        Format("Asigne a mano la dirección IP {0} al controlador.", ip);

    public static string ProtectionOff(string variable) =>
        Format(
            "El proyecto se creó sin protección de la CPU: acceso total sin contraseña y datos "
            + "confidenciales sin proteger. Si la necesita, actívela a mano en «Protección y "
            + "seguridad» de la CPU, o defina la variable de entorno {0} antes de crear el proyecto.",
            variable);

    public static string ProtectionRejected() =>
        "TIA Portal rechazó la contraseña de la CPU: revise que cumpla la política de contraseñas "
        + "(mayúsculas, minúsculas, dígitos y símbolos). El proyecto se creó sin protección de la CPU; "
        + "si la necesita, actívela a mano en «Protección y seguridad» de la CPU.";

    public static string ProtectionNotRemoved() =>
        "No se pudo quitar la protección predeterminada de la CPU. Configure a mano «Protección y "
        + "seguridad» de la CPU; sin eso el proyecto no compila.";

    public static string ProtectionNotAvailable() =>
        "La CPU no ofrece los servicios de protección por Openness. Configure a mano «Protección y "
        + "seguridad» de la CPU.";

    public const string TiaFullAccessPassword =
        "Falta la contraseña de acceso total de la CPU (protección de acceso).";

    public const string TiaConfidentialPassword =
        "Falta la contraseña de los datos confidenciales de la configuración del PLC.";

    public const string TiaCertificate =
        "El certificado de comunicación del PLC necesita la contraseña de los datos confidenciales.";

    public const string TiaFullAccessUser =
        "Ningún usuario del proyecto tiene el derecho de acceso total (gestión de usuarios).";

    public const string TiaDisplayPassword =
        "La pantalla de la CPU no tiene protección por contraseña.";

    public const string TiaNoProtectionLevel =
        "La CPU no tiene un nivel de protección configurado (acceso total sin contraseña).";

    public const string TiaRackGap =
        "Hay una ranura vacía entre los módulos: van uno a continuación del otro, sin huecos.";

    public const string LogixAliasTarget =
        "Un tag alias apunta a una E/S que no existe: revise la ranura y el canal del módulo.";

    public const string LogixModuleProfile =
        "El perfil del módulo no está instalado en Studio 5000.";

    public static string UnknownCompilerMessage(string platform) =>
        Format("Mensaje del compilador de {0} sin clasificar.", ProductName(platform));

    public static string ProjectNotFound(string path) =>
        Format("No existe el proyecto {0}.", path);

    public static string TiaTagNotDefined(string tag) =>
        Format("El operando «{0}» no está declarado.", tag);

    public const string TiaBlockError = "El compilador de TIA Portal rechazó la lógica del bloque.";

    public const string LogixTagNotFound =
        "Un operando no está declarado. Studio 5000 no informa cuál ni en qué escalón.";

    public const string LogixNotOutput =
        "Un escalón no termina en una instrucción de salida. Studio 5000 no informa cuál.";

    public const string LogixInvalidType =
        "Una instrucción recibe un operando de un tipo que no admite. Studio 5000 no informa cuál.";

    public static string BlockAlreadyExists(string block) =>
        Format("El bloque {0} ya existe; no se reemplaza sin confirmación del ingeniero.", block);

    public static string BlockImportRejected(string platform, string block) =>
        Format("{0} rechazó la importación del bloque {1}.", ProductName(platform), block);

    public static string BlockNotFound(string block) =>
        Format("El proyecto no tiene un bloque llamado {0}; impórtelo antes de llamarlo.", block);

    public static string CallTargetNotFound(string target) =>
        Format("El proyecto no tiene un bloque o rutina de programa llamado {0} donde agregar la llamada.", target);

    public static string CallUnknownParameter(string parameter, string block) =>
        Format("El bloque {1} no tiene un parámetro llamado {0}.", parameter, block);

    public static string CallMissingArgument(string parameter, string block) =>
        Format("Falta el operando del parámetro {0} del bloque {1}; en Studio 5000 la llamada los necesita todos.", parameter, block);

    public static string CallNotAdded(string platform, string target) =>
        Format("{0} rechazó la llamada en {1}.", ProductName(platform), target);

    public static string InstanceNotCreated(string platform, string instance) =>
        Format("{0} no pudo crear la instancia {1}.", ProductName(platform), instance);

    public static string ProgramNotCreated(string program) =>
        Format("No se pudo crear el programa {0} en Studio 5000.", program);

    public static string ProjectOtherVersion(string extension) =>
        Format(
            "El proyecto es de otra versión de TIA Portal ({0}) y este agente trabaja con V20 (.ap20). "
            + "Ábralo y actualícelo usted a V20; el agente no migra proyectos.",
            extension);

    public static string ProjectWrongFile(string platform, string extension) =>
        Format("El archivo no es un proyecto de {0}: se espera un archivo {1}.", ProductName(platform), extension);

    public static string ProjectInUse(string platform) =>
        Format(
            "El proyecto parece estar abierto en {0}. El agente no cierra programas que no abrió: "
            + "guarde el proyecto, ciérrelo y vuelva a pedirlo.",
            ProductName(platform));

    public static string ProjectOpenElsewhere(string platform) =>
        Format(
            "El proyecto está abierto en otra instancia de {0}. El agente no cierra programas que no "
            + "abrió. Ciérrelo en esa instancia y repita la solicitud.",
            ProductName(platform));

    public static string ProjectNotRead(string platform) =>
        Format(
            "{0} no pudo leer el proyecto (puede ser de otra versión, estar protegido o no ser un "
            + "proyecto válido). No se cambió nada.",
            ProductName(platform));

    public static string BlockInterfaceNotCompiled(string block) =>
        Format(
            "No se pudo leer la interfaz de {0}: el bloque no compila. Compile el proyecto y corrija "
            + "sus errores para leerlo.",
            block);

    public static string BlockInterfaceNotRead(string block, string original) =>
        Format("No se pudo leer la interfaz de {0}: «{1}».", block, original);

    public static string BlockNotInProject(string block, IEnumerable<string> available)
    {
        var names = available.ToList();
        return names.Count == 0
            ? Format("El proyecto no tiene un bloque llamado {0}; no tiene bloques con lógica.", block)
            : Format("El proyecto no tiene un bloque llamado {0}. Bloques disponibles: {1}.", block, string.Join(", ", names));
    }

    public static string RoutineInSeveralPrograms(string routine, IEnumerable<string> programs) =>
        Format("Hay una rutina {0} en varios programas ({1}); indique el programa.", routine, string.Join(", ", programs));

    public static string BlockWithoutLogic(string block) =>
        Format("{0} es un bloque de datos y no tiene lógica que leer.", block);

    public static string BlockNotExportedNotCompiled(string block) =>
        Format(
            "No se pudo leer la lógica de {0}: el bloque no compila. Compile el proyecto y corrija "
            + "sus errores para leerlo.",
            block);

    public static string BlockNotExported(string platform, string block) =>
        Format(
            "{0} no pudo exportar {1} (puede estar protegido). No se cambió nada.",
            ProductName(platform),
            block);

    public static string ReadNotLadder(string language) =>
        Format("El bloque está en {0}; solo se convierte Ladder.", language);

    public static string ReadUnknownInstruction(string instruction) =>
        Format("La instrucción {0} no está en el Ladder neutral.", instruction);

    public static string ReadTooDeep() =>
        "Las ramas en paralelo tienen más de dos niveles.";

    public static string ReadOperandOutside(string operand) =>
        Format(
            "El operando {0} no es una variable de la interfaz con un tipo que la instrucción "
            + "admita en el Ladder neutral.",
            operand);

    public static string ReadShape(string detail) =>
        Format("La red no cabe en el Ladder neutral: {0}.", detail);

    public static string NetworkNotInBlock(string block, int index, IEnumerable<int> existing) =>
        Format(
            "{0} no tiene la red o el escalón {1}; tiene: {2}. No se cambió nada.",
            block,
            index,
            string.Join(", ", existing));

    public static string NetworkOnlyBitLogic(string instruction) =>
        Format(
            "En un OB o en una rutina solo se puede reemplazar una red con contactos y bobinas sobre "
            + "tags (NO, NC, OR, COIL, SET, RESET). La instrucción {0} necesita variables propias de "
            + "un bloque o el tipo de sus operandos, que aquí no se conocen. No se cambió nada.",
            instruction);

    public static string NetworkTagName(string operand) =>
        Format(
            "«{0}» no es el nombre simple de un tag. En un OB o en una rutina los operandos de la "
            + "red nueva deben ser tags del proyecto, sin miembros ni direcciones. No se cambió nada.",
            operand);

    public static string NetworkInterfaceOutside(string block) =>
        Format(
            "La interfaz de {0} tiene variables fuera del Ladder neutral; no se puede escribir una "
            + "red para ese bloque. No se cambió nada.",
            block);

    public static string NetworkPresetNeedsBlock(string instance) =>
        Format(
            "En Studio 5000 el preajuste de «{0}» es el valor de su tag y no parte del escalón: "
            + "reemplazar el escalón no puede cambiarlo ni usar un temporizador o contador que el "
            + "bloque no usa todavía. Reemplace el bloque completo con import_block. No se cambió nada.",
            instance);

    public static string NetworkNotReplaced(string platform, string block, int index) =>
        Format(
            "{0} no reemplazó la red o el escalón {1} de {2}. No se cambió nada.",
            ProductName(platform),
            index,
            block);

    public static string ProjectCopyNotOpened(string platform) =>
        Format(
            "{0} no pudo abrir la copia del proyecto (puede ser de otra versión o estar protegido). "
            + "No se dejó ninguna copia. Agregue el bloque a mano o revise el proyecto.",
            ProductName(platform));

    public static string LadderInstructionNotRepresentable(string platform, int network, string instruction) =>
        Format(
            "La instrucción {0} de la red {1} no se puede representar en {2}; no se generó el bloque.",
            instruction,
            network,
            ProductName(platform));

    public static string LadderMissingField(string platform, int network, string instruction, string field) =>
        Format(
            "A la instrucción {0} de la red {1} le falta «{2}»; no se generó el bloque para {3}.",
            instruction,
            network,
            field,
            ProductName(platform));

    public static string LadderUnknownOperand(string platform, int network, string operand) =>
        Format(
            "El operando «{0}» de la red {1} no está declarado; no se generó el bloque para {2}.",
            operand,
            network,
            ProductName(platform));

    private static string TagsOf(IEnumerable<string> tags)
    {
        var names = tags.ToList();
        return names.Count == 0
            ? "."
            : Format(" y cree sus tags: {0}.", string.Join(", ", names));
    }

    public static string TagNotInProject(string tag) =>
        Format("El proyecto no tiene un tag llamado {0}.", tag);

    public static string TagNameNotValid(string name) =>
        Format(
            "«{0}» no es un nombre de tag válido: empieza con una letra o un guion bajo, solo lleva letras sin tilde, "
            + "números y guion bajo, y tiene 40 caracteres como máximo.",
            name);

    public static string TagNameInUse(string tag, string name) =>
        Format("No se renombró {0}: el proyecto ya tiene un tag llamado {1}.", tag, name);

    public static string TagNotUpdated(string platform, string tag) =>
        Format("{0} no actualizó el tag {1}.", ProductName(platform), tag);

    public static string TagsNotRead(string platform) =>
        Format("{0} no pudo leer o guardar los tags del proyecto.", ProductName(platform));

    public static string TagRenameManual(string tag, string name) =>
        Format(
            "Studio 5000 no permite renombrar un tag por su SDK. En Controller Tags cambie el nombre de {0} a {1}.",
            tag,
            name);

    private static string Format(string format, params object[] arguments) =>
        string.Format(CultureInfo.InvariantCulture, format, arguments);
}
