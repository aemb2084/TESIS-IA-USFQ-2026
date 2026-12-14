using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-LEER-ESTRUCTURA: read_project of mcp-logix against a simulated engine. The
/// exports have the form measured in TESIS-TASK-C2-FACTIBILIDAD; the AOI and the program are the
/// exports of the author's own project kept in <c>Feasibility/handmade/</c>.
/// </summary>
public sealed class LogixProjectReaderTests : IDisposable
{
    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _log = [];
    private readonly FakeEngine _engine = new();

    public LogixProjectReaderTests() => File.WriteAllText(_project, "x");

    public void Dispose() => File.Delete(_project);

    private static string Handmade(string file) => File.ReadAllText(Path.Combine(
        LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", "handmade", file));

    /// <summary>Answers each XPath with a document written for the test.</summary>
    private sealed class FakeEngine : ILogixBlockEngine
    {
        public Dictionary<string, string> Exports { get; } = new()
        {
            ["Controller/Modules"] = Document("Modules", Module("Local", "1756-L85E", 38, ("ICP", "0", false), ("Ethernet", "192.168.1.10", false))),
            ["Controller/Tags"] = Document("Tags"),
            ["Controller/Programs"] = Document("Programs"),
            ["Controller/AddOnInstructionDefinitions"] = Document("AddOnInstructionDefinitions"),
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
            return ExportFailure != null
                ? throw new InvalidOperationException(ExportFailure)
                : Task.FromResult(Exports[xPath]);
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

    private static string Document(string collection, params XElement[] items) =>
        new XElement("RSLogix5000Content",
            new XElement("Controller", new XAttribute("Use", "Context"), new XAttribute("Name", "Mezcladora_01"),
                new XElement(collection, new XAttribute("Use", "Target"), items))).ToString();

    private static XElement Module(string name, string catalog, int major, params (string Type, string Address, bool Upstream)[] ports) =>
        new("Module", new XAttribute("Name", name), new XAttribute("CatalogNumber", catalog), new XAttribute("Major", major),
            new XElement("Ports", ports.Select((port, index) => new XElement("Port",
                new XAttribute("Id", index + 1), new XAttribute("Address", port.Address), new XAttribute("Type", port.Type), new XAttribute("Upstream", port.Upstream ? "true" : "false")))));

    private static XElement Tag(string name, string type, string? alias = null)
    {
        var tag = new XElement("Tag", new XAttribute("Name", name), new XAttribute("TagType", alias == null ? "Base" : "Alias"));
        tag.Add(alias == null ? new XAttribute("DataType", type) : new XAttribute("AliasFor", alias));
        return tag;
    }

    private LogixProjectReader Reader(bool connects = true, string failure = "timeout") => new(
        _engine,
        async open =>
        {
            if (!connects)
            {
                return new SessionOpenResult(false, 3, "No se pudo abrir la sesión con Studio 5000.", failure);
            }
            await open();
            return new SessionOpenResult(true, 1, "");
        },
        _log.Add);

    private ReadProjectInput Input(string? path = null) => new() { Platform = Platforms.Logix, ProjectPath = path ?? _project };

    // Scenario 1: controller, modules and tags come back with the names of the project model.
    [Fact]
    public async Task Scenario1_ControllerModulesAndTagsMatchTheProjectModel()
    {
        _engine.Exports["Controller/Modules"] = Document("Modules",
            Module("Local", "1756-L85E", 38, ("ICP", "0", false), ("Ethernet", "192.168.1.10", false)),
            Module("DI_Slot01", "1756-IB16D", 2, ("ICP", "1", true)),
            Module("AO_Slot04", "1756-OF6CI", 1, ("ICP", "4", true)));
        _engine.Exports["Controller/Tags"] = Document("Tags",
            Tag("Local:1:I", "AB:1756_DI_DC_Diag:I:0"),
            Tag("DI_000", "", "Local:1:I.Data.0"),
            Tag("AO_000", "", "Local:4:O.Ch0Data"),
            Tag("Motor_01", "Motor_AOI"));

        var result = await Reader().ReadAsync(Input());

        Assert.Empty(result.Errors);
        var controller = result.Controller!;
        Assert.Equal(("Mezcladora_01", "1756-L85E", "38", "192.168.1.10"), (controller.Name, controller.CatalogRef, controller.Firmware, controller.Ip));
        Assert.Equal(new[] { 1, 4 }, result.Modules.Select(module => module.Slot));
        Assert.Equal(new[] { "1756-IB16D", "1756-OF6CI" }, result.Modules.Select(module => module.CatalogRef));
        Assert.Equal("DI_Slot01", result.Modules[0].Name);
        // The tags the modules define are not tags of the engineer.
        Assert.Equal(new[] { "DI_000", "AO_000", "Motor_01" }, result.Tags.Select(tag => tag.Name));
        var alias = result.Tags[0];
        Assert.Equal(("", "Local:1:I.Data.0", TagScopes.Controller), (alias.Type, alias.Address, alias.Scope));
        Assert.Equal(("Motor_AOI", ""), (result.Tags[2].Type, result.Tags[2].Address));
    }

    // Scenarios 2 and 3 with the author's project: the interface of the AOI, the routine with
    // its program and the program tags.
    [Fact]
    public async Task Scenario2_3_TheAoiInterfaceTheRoutinesAndTheProgramTagsOfAnExistingProject()
    {
        _engine.Exports["Controller/Modules"] = Document("Modules", Module("Local", "1756-L81E", 38, ("ICP", "0", false), ("Ethernet", "", false)));
        _engine.Exports["Controller/Programs"] = Handmade("Programs.L5X");
        _engine.Exports["Controller/AddOnInstructionDefinitions"] = Handmade("AddOnInstructionDefinitions.L5X");

        var result = await Reader().ReadAsync(Input());

        Assert.Empty(result.Errors);
        Assert.Equal("1756-L81E", result.Controller!.CatalogRef);
        Assert.Null(result.Controller.Ip);
        Assert.Empty(result.Modules);
        Assert.Equal(
            new[] { "MainProgram:program:", "MainRoutine:routine:RLL", "ON_OFF_AOI:aoi:RLL" },
            result.Blocks.Select(block => $"{block.Name}:{block.Kind}:{block.Language}"));
        Assert.Null(result.Blocks[0].Interface);
        Assert.Equal("MainProgram", result.Blocks[1].Program);
        Assert.Null(result.Blocks[1].Interface);
        var aoi = result.Blocks[2].Interface!;
        // EnableIn and EnableOut are added by Studio 5000 and are not parameters of the engineer.
        Assert.Equal(new[] { "ON:BOOL", "OFF:BOOL" }, aoi.Inputs.Select(variable => variable.Name + ":" + variable.Type));
        Assert.Equal(new[] { "COUNT:INT", "OUT:BOOL" }, aoi.Outputs.Select(variable => variable.Name + ":" + variable.Type));
        Assert.Equal("CTU1:COUNTER", aoi.Statics.Select(variable => variable.Name + ":" + variable.Type).Single());
        Assert.Null(result.Blocks[2].Program);
        var programTag = Assert.Single(result.Tags);
        Assert.Equal(("AOI1", "ON_OFF_AOI", "MainProgram"), (programTag.Name, programTag.Type, programTag.Scope));
    }

    [Fact]
    public async Task AModuleThatIsNotInTheLocalChassisIsLeftOut()
    {
        _engine.Exports["Controller/Modules"] = Document("Modules",
            Module("Local", "1756-L85E", 38, ("ICP", "0", false), ("Ethernet", "192.168.1.10", false)),
            Module("Variador", "PowerFlex 525-EENET", 1, ("Ethernet", "192.168.1.20", true)));

        var result = await Reader().ReadAsync(Input());

        Assert.Empty(result.Modules);
        Assert.Empty(result.Errors);
    }

    // read_project never changes the project.
    [Fact]
    public async Task ReadingNeverImportsOrSaves()
    {
        await Reader().ReadAsync(Input());

        Assert.All(_engine.Calls, call => Assert.True(call == "open" || call.StartsWith("export:", StringComparison.Ordinal), call));
    }

    // Scenario 4: what cannot be read comes back as one structured error, without a partial structure.
    [Fact]
    public async Task Scenario4_AProjectThatDoesNotExistIsAnErrorAndStudio5000IsNotAsked()
    {
        var result = await Reader().ReadAsync(Input(Path.Combine(Path.GetTempPath(), "no-existe.ACD")));

        var error = Assert.Single(result.Errors);
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.Contains("no-existe.ACD", error.Message);
        Assert.Null(result.Controller);
        Assert.Empty(_engine.Calls);
    }

    [Fact]
    public async Task Scenario4_AProjectTheSdkCannotReadKeepsTheOriginalMessageAndNothingPartial()
    {
        _engine.ExportFailure = "The project was created with a newer version.";

        var result = await Reader().ReadAsync(Input());

        var error = Assert.Single(result.Errors);
        Assert.Contains("leer el proyecto", error.Message);
        Assert.Contains("newer version", error.OriginalMessage);
        Assert.Null(result.Controller);
        Assert.Empty(result.Blocks);
    }

    // Measured: for a file that is not a project the SDK answers at once with its own error.
    // That is a project that cannot be read, not a session that did not open.
    [Fact]
    public async Task Scenario4_AFileTheSdkRejectsIsReportedAsAProjectThatCannotBeRead()
    {
        var result = await Reader(connects: false, failure: "OperationFailedException: No revision could be found that matches the given search criteria.").ReadAsync(Input());

        var error = Assert.Single(result.Errors);
        Assert.Contains("leer el proyecto", error.Message);
        Assert.DoesNotContain("sesión", error.Message);
        Assert.Contains("No revision could be found", error.OriginalMessage);
    }

    [Fact]
    public async Task Scenario4_AnotherPlatformOrNoSessionIsAnError()
    {
        var other = await Reader().ReadAsync(new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = _project });
        Assert.Contains("tia", Assert.Single(other.Errors).Message);

        var closed = await Reader(connects: false).ReadAsync(Input());
        var error = Assert.Single(closed.Errors);
        Assert.Contains("sesión", error.Message);
        Assert.Equal("timeout", error.OriginalMessage);
    }
}
