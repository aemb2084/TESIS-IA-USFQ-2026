using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-EXPORTAR-BLOQUE: export_block of mcp-logix against a simulated engine. The
/// exports are those of own projects kept in <c>Feasibility/</c>.
/// </summary>
public sealed class LogixBlockExporterTests : IDisposable
{
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";
    private const string ProgramsPath = "Controller/Programs";

    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _log = [];
    private readonly FakeEngine _engine = new();

    public LogixBlockExporterTests() => File.WriteAllText(_project, "x");

    public void Dispose() => File.Delete(_project);

    private static string Feasibility(string folder, string file) => File.ReadAllText(Path.Combine(
        LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", folder, file));

    private static string Empty(string collection) =>
        new XElement("RSLogix5000Content", new XElement("Controller", new XElement(collection, new XAttribute("Use", "Target")))).ToString();

    private static string Programs(params (string Program, string Routine, string Type, string Rung)[] routines) =>
        new XElement("RSLogix5000Content", new XElement("Controller", new XElement("Programs", new XAttribute("Use", "Target"),
            routines.GroupBy(routine => routine.Program).Select(program => new XElement("Program", new XAttribute("Name", program.Key),
                new XElement("Routines", program.Select(routine => new XElement("Routine", new XAttribute("Name", routine.Routine), new XAttribute("Type", routine.Type),
                    new XElement("RLLContent", new XElement("Rung", new XAttribute("Number", 0), new XElement("Text", routine.Rung)))))))))))
        .ToString();

    private sealed class FakeEngine : ILogixBlockEngine
    {
        public Dictionary<string, string> Exports { get; } = new()
        {
            [AoisPath] = Empty("AddOnInstructionDefinitions"),
            [ProgramsPath] = Empty("Programs"),
        };

        public List<string> Calls { get; } = [];

        public string? ExportFailure { get; set; }

        public Task EnsureOpenAsync(string acdPath)
        {
            Calls.Add("open");
            return Task.CompletedTask;
        }

        public Task SaveAsync()
        {
            Calls.Add("save");
            return Task.CompletedTask;
        }

        public Task<string> ExportAsync(string xPath)
        {
            Calls.Add("export:" + xPath);
            return ExportFailure != null ? throw new InvalidOperationException(ExportFailure) : Task.FromResult(Exports[xPath]);
        }

        public Task<LogixImportResult> ImportAsync(string xPath, string l5x)
        {
            Calls.Add("import");
            return Task.FromResult(LogixImportResult.Success);
        }

        public Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x)
        {
            Calls.Add("rungs");
            return Task.FromResult(LogixImportResult.Success);
        }
    }

    private LogixBlockExporter Exporter(bool connects = true) => new(
        _engine,
        async open =>
        {
            if (!connects)
            {
                return new SessionOpenResult(false, 3, "No se pudo abrir la sesión con Studio 5000.", "timeout");
            }
            await open();
            return new SessionOpenResult(true, 1, "");
        },
        _log.Add);

    private ExportBlockInput Input(string block, string? program = null, string? path = null) =>
        new() { Platform = Platforms.Logix, ProjectPath = path ?? _project, BlockName = block, Program = program };

    // Scenario 1: an AOI of the product comes back as the ladder_block that was imported.
    [Fact]
    public async Task Scenario1_AnAoiOfTheProductComesBackAsItsLadderBlock()
    {
        _engine.Exports[AoisPath] = Feasibility("exported", "Motor_AOI.L5X");
        var expected = ContractJson.Deserialize<LadderBlock>(Feasibility("exported", "Motor_AOI.ladder.json"));

        var result = await Exporter().ExportAsync(Input("motor_aoi"));

        Assert.Empty(result.Errors);
        Assert.Equal(("Motor_AOI", BlockKinds.Aoi, "RLL"), (result.Name, result.Kind, result.Language));
        Assert.Equal(ContractJson.Serialize(expected), ContractJson.Serialize(result.Block!));
        Assert.Equal(new[] { 0, 1, 2 }, result.Networks.Select(network => network.Index));
        Assert.All(result.Networks, network => Assert.Equal(NetworkStatus.Converted, network.Status));
        Assert.Equal(new[] { "Arranque:BOOL", "Paro:BOOL" }, result.Interface!.Inputs.Select(variable => variable.Name + ":" + variable.Type));
    }

    // Scenario 2: a routine in structured text is returned unsupported with its text, without error.
    [Fact]
    public async Task Scenario2_ARoutineInStructuredTextIsUnsupportedWithItsTextAndWithoutError()
    {
        _engine.Exports[ProgramsPath] = Feasibility("exported", "Escalar_ST.L5X");

        var result = await Exporter().ExportAsync(Input("Escalar_ST"));

        Assert.Empty(result.Errors);
        Assert.Equal((BlockKinds.Routine, "ST"), (result.Kind, result.Language));
        Assert.Null(result.Block);
        Assert.Null(result.Interface);
        var entry = Assert.Single(result.Networks);
        Assert.Equal(NetworkStatus.Unsupported, entry.Status);
        Assert.Contains("END_IF;", entry.Source);
    }

    // The author's project: the AOI rung by rung and the routine with its call.
    [Fact]
    public async Task TheHandmadeAoiAndRoutineAreReturnedRungByRung()
    {
        _engine.Exports[AoisPath] = Feasibility("handmade", "AddOnInstructionDefinitions.L5X");
        _engine.Exports[ProgramsPath] = Feasibility("handmade", "Programs.L5X");

        var aoi = await Exporter().ExportAsync(Input("ON_OFF_AOI"));
        var routine = await Exporter().ExportAsync(Input("MainRoutine", "MainProgram"));

        Assert.Empty(aoi.Errors);
        Assert.Equal(new[] { NetworkStatus.Converted, NetworkStatus.Unsupported }, aoi.Networks.Select(network => network.Status));
        Assert.Null(aoi.Block);
        Assert.Empty(routine.Errors);
        Assert.Equal(BlockKinds.Routine, routine.Kind);
        Assert.Contains("ON_OFF_AOI", Assert.Single(routine.Networks).Reason);
    }

    [Fact]
    public async Task ARoutineThatExistsInTwoProgramsNeedsItsProgram()
    {
        _engine.Exports[ProgramsPath] = Programs(("Linea_1", "Marcha", "RLL", "XIC(A)OTE(B);"), ("Linea_2", "Marcha", "RLL", "XIO(A)OTE(B);"));

        var ambiguous = await Exporter().ExportAsync(Input("Marcha"));
        var second = await Exporter().ExportAsync(Input("Marcha", "linea_2"));

        Assert.Contains("Linea_1, Linea_2", Assert.Single(ambiguous.Errors).Message);
        Assert.Empty(ambiguous.Networks);
        Assert.Empty(second.Errors);
        Assert.Equal(LadderInstructions.NormallyClosed, second.Networks.Single().Network!.Conditions.Single().Instruction);
    }

    // Scenario 4: a block that does not exist names the ones that do.
    [Fact]
    public async Task Scenario4_ABlockThatDoesNotExistIsAnErrorWithTheAvailableNames()
    {
        _engine.Exports[AoisPath] = Feasibility("handmade", "AddOnInstructionDefinitions.L5X");
        _engine.Exports[ProgramsPath] = Feasibility("handmade", "Programs.L5X");

        var result = await Exporter().ExportAsync(Input("No_Existe"));
        var wrongProgram = await Exporter().ExportAsync(Input("MainRoutine", "Otro"));

        var error = Assert.Single(result.Errors);
        Assert.Contains("No_Existe", error.Message);
        Assert.Contains("ON_OFF_AOI", error.Message);
        Assert.Contains("MainRoutine", error.Message);
        Assert.Null(result.Kind);
        Assert.Empty(result.Networks);
        Assert.Single(wrongProgram.Errors);
    }

    [Fact]
    public async Task WhatTheSdkRefusesKeepsTheManufacturerMessage()
    {
        _engine.ExportFailure = "The routine is source protected.";

        var result = await Exporter().ExportAsync(Input("MainRoutine"));

        var error = Assert.Single(result.Errors);
        Assert.Contains("MainRoutine", error.Message);
        Assert.Contains("source protected", error.OriginalMessage);
        Assert.Empty(result.Networks);
    }

    // export_block never changes the project.
    [Fact]
    public async Task ExportingNeverImportsOrSaves()
    {
        await Exporter().ExportAsync(Input("Cualquiera"));

        Assert.All(_engine.Calls, call => Assert.True(call == "open" || call.StartsWith("export:", StringComparison.Ordinal), call));
    }

    [Fact]
    public async Task AnotherPlatformAMissingProjectOrNoSessionIsAnError()
    {
        var other = await Exporter().ExportAsync(new ExportBlockInput { Platform = Platforms.Tia, ProjectPath = _project, BlockName = "X" });
        Assert.Contains("tia", Assert.Single(other.Errors).Message);

        var missing = await Exporter().ExportAsync(Input("X", null, Path.Combine(Path.GetTempPath(), "no-existe.ACD")));
        Assert.Contains("no-existe.ACD", Assert.Single(missing.Errors).Message);

        var closed = await Exporter(connects: false).ExportAsync(Input("X"));
        Assert.Contains("sesión", Assert.Single(closed.Errors).Message);
    }
}
