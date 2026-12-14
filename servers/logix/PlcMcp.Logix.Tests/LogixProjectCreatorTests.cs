using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C1-CREAR-PROYECTO: create_project of mcp-logix against a simulated engine.
/// </summary>
public sealed class LogixProjectCreatorTests : IDisposable
{
    private readonly string _work = Directory.CreateTempSubdirectory("plcmcp-logix-").FullName;
    private readonly List<string> _log = [];

    public void Dispose() => Directory.Delete(_work, true);

    private sealed class FakeEngine : ILogixEngine
    {
        public List<(string XPath, string L5x)> Imports { get; } = [];

        public List<string> Calls { get; } = [];

        /// <summary>Module names whose import the platform rejects.</summary>
        public HashSet<string> Rejected { get; } = [];

        public Task CreateAsync(string acdPath, string processor, int majorRevision, string name)
        {
            Calls.Add($"Create {Path.GetFileName(acdPath)} {processor} {majorRevision} {name}");
            return Task.CompletedTask;
        }

        public Task<string> ExportAsync() => Task.FromResult(L5xTests.OwnSample);

        public Task<LogixImportResult> ImportAsync(string xPath, string l5x)
        {
            Imports.Add((xPath, l5x));
            var rejected = Rejected.Any(name => l5x.Contains($"TargetName=\"{name}\"", StringComparison.Ordinal));
            return Task.FromResult(rejected
                ? LogixImportResult.Failed("RxIOCsE_PROFILE_NOT_FOUND - Module profile could not be found.")
                : LogixImportResult.Success);
        }

        public Task SaveAsync()
        {
            Calls.Add("Save");
            return Task.CompletedTask;
        }
    }

    private static ProjectModel Model() => new()
    {
        Platform = "logix",
        ProjectName = "Mezcladora_01",
        Controller = new ControllerSpec { CatalogRef = "1756-L85E", Firmware = "38", Ip = "192.168.1.10" },
        Rack = new RackSpec { CatalogRef = "1756-A17", Slots = 17 },
        Modules =
        [
            new ModuleSpec { Slot = 1, CatalogRef = "TEST-DI16", Kind = "DI", Channels = 16 },
            new ModuleSpec { Slot = 2, CatalogRef = "TEST-AO2", Kind = "AO", Channels = 2 },
        ],
        Tags =
        [
            new TagSpec { Name = "DI_000", Kind = "DI", Slot = 1, Channel = 0 },
            new TagSpec { Name = "DI_001", Kind = "DI", Slot = 1, Channel = 1, Reserve = true },
            new TagSpec { Name = "AO_000", Kind = "AO", Slot = 2, Channel = 0 },
        ],
    };

    private CreateProjectInput Input(ProjectModel? model = null) =>
        new() { ProjectModel = model ?? Model(), WorkDir = _work };

    private LogixProjectCreator Creator(FakeEngine engine, bool connects = true) =>
        new(
            engine,
            ModuleTemplateReader.Parse(L5xTests.OwnSample),
            open => connects
                ? Open(open)
                : Task.FromResult(new SessionOpenResult(false, 3, "No se pudo abrir la sesión con Studio 5000.")),
            _log.Add);

    private static async Task<SessionOpenResult> Open(Func<Task> open)
    {
        await open();
        return new SessionOpenResult(true, 1, "");
    }

    [Fact]
    public async Task Scenario1_TheProjectIsCreatedModuleByModuleWithItsTagsAndIp()
    {
        var engine = new FakeEngine();

        var result = await Creator(engine).CreateAsync(Input());

        Assert.Empty(result.Errors);
        Assert.Empty(result.NotCreated);
        Assert.Equal(Path.Combine(_work, "Mezcladora_01.ACD"), result.ProjectPath);
        Assert.Equal(
            new[]
            {
                "project:Mezcladora_01",
                "controller:1756-L85E",
                "module:1:TEST-DI16",
                "module:2:TEST-AO2",
                "tags:3",
                "ip:192.168.1.10",
            },
            result.Created);
        Assert.Equal("Create Mezcladora_01.ACD 1756-L85E 38 Mezcladora_01", engine.Calls[0]);
        Assert.Equal("Save", engine.Calls[^1]);
        // One partial import per module (path 2), then the tags, then the controller with the IP.
        Assert.Equal(
            new[] { "Controller/Modules", "Controller/Modules", "Controller/Tags", "Controller/Modules" },
            engine.Imports.Select(import => import.XPath));
        Assert.Contains("TargetName=\"DI_Slot01\"", engine.Imports[0].L5x);
        Assert.Contains("AliasFor=\"Local:2:O.Ch0Data\"", engine.Imports[2].L5x);
        Assert.Contains("Address=\"192.168.1.10\"", engine.Imports[3].L5x);
    }

    [Fact]
    public async Task Scenario2_AModuleThePlatformRejectsIsReportedWithTheOriginalErrorAndTheRestIsCreated()
    {
        var engine = new FakeEngine();
        engine.Rejected.Add("AO_Slot02");

        var result = await Creator(engine).CreateAsync(Input());

        Assert.Empty(result.Errors);
        Assert.Contains("module:1:TEST-DI16", result.Created);
        Assert.Contains("tags:2", result.Created);
        var module = Assert.Single(result.NotCreated);
        Assert.Equal("module:2:TEST-AO2", module.Item);
        Assert.Contains("RxIOCsE_PROFILE_NOT_FOUND", module.OriginalMessage);
        Assert.Contains("ranura 2", module.ManualInstruction);
        Assert.Contains("AO_000", module.ManualInstruction);
        // The tag of the rejected module is not imported: its alias would have no target.
        Assert.DoesNotContain("AO_000", engine.Imports.Single(i => i.XPath == "Controller/Tags").L5x);
    }

    [Fact]
    public async Task Scenario2_AModuleWithoutConnectionTemplateIsReportedWithoutCallingThePlatform()
    {
        var model = Model();
        model.Modules[1].CatalogRef = "1756-XYZ";
        var engine = new FakeEngine();

        var result = await Creator(engine).CreateAsync(Input(model));

        var module = Assert.Single(result.NotCreated);
        Assert.Equal("module:2:1756-XYZ", module.Item);
        Assert.Equal(3, engine.Imports.Count);
        Assert.Contains("module:1:TEST-DI16", result.Created);
    }

    [Fact]
    public async Task Scenario3_AnExistingProjectIsNotOverwrittenAndTheEngineIsNotTouched()
    {
        var existing = Path.Combine(_work, "Mezcladora_01.ACD");
        File.WriteAllText(existing, "original");
        var engine = new FakeEngine();

        var result = await Creator(engine).CreateAsync(Input());

        Assert.Null(result.ProjectPath);
        Assert.Contains("no se sobrescribe", Assert.Single(result.Errors).Message);
        Assert.Empty(engine.Calls);
        Assert.Equal("original", File.ReadAllText(existing));
    }

    [Fact]
    public async Task WhenTheSessionDoesNotOpenTheErrorAsksForTheEngineer()
    {
        var engine = new FakeEngine();

        var result = await Creator(engine, connects: false).CreateAsync(Input());

        Assert.Null(result.ProjectPath);
        Assert.Contains("Studio 5000", Assert.Single(result.Errors).Message);
        Assert.Empty(engine.Imports);
    }

    [Fact]
    public async Task TheLogNamesThePlatformAndTheTool()
    {
        await Creator(new FakeEngine()).CreateAsync(Input());

        Assert.NotEmpty(_log);
        Assert.All(_log, line => Assert.StartsWith("[logix] create_project:", line));
    }
}
