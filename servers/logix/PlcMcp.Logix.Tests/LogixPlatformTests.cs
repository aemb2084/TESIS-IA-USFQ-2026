using System.Text.Json;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C1-CREAR-PROYECTO, platform: needs Studio 5000 V38 and the Logix Designer SDK.
/// Run by hand: <c>dotnet test PlcMcp.slnx -p:VSTestTestCaseFilter="Category=Platform"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixPlatformTests(ITestOutputHelper output)
{
    internal static readonly string Work = Path.Combine(
        RepoRoot(), "eval", "work", "platform", "logix-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

    private async Task<CreateProjectResult> CreateAsync(LogixTools tools, CreateProjectInput input)
    {
        Directory.CreateDirectory(Work);
        input.WorkDir = Work;
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await tools.CreateProjectAsync(arguments.RootElement);
        output.WriteLine("create_project -> " + json);
        return ContractJson.Deserialize<CreateProjectResult>(json);
    }

    internal static CreateProjectInput FixtureInput() =>
        ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
            RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "logix.json")));

    [Fact]
    public async Task Scenario1_TheFixtureProjectIsCreatedInStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);

        var result = await CreateAsync(tools, FixtureInput());

        Assert.Empty(result.Errors);
        Assert.Empty(result.NotCreated);
        Assert.True(File.Exists(result.ProjectPath), result.ProjectPath);
        Assert.EndsWith(".ACD", result.ProjectPath);
        Assert.Contains("controller:1756-L85E", result.Created);
        Assert.Contains("module:1:1756-IB16D", result.Created);
        Assert.Contains("module:2:1756-OB16D", result.Created);
        Assert.Contains("module:3:1756-IF6I", result.Created);
        Assert.Contains("module:4:1756-OF6CI", result.Created);
        Assert.Contains("tags:5", result.Created);
        Assert.Contains("ip:192.168.1.10", result.Created);

        // Scenario 3: the same request again does not overwrite the project.
        var stamp = File.GetLastWriteTimeUtc(result.ProjectPath!);
        var again = await CreateAsync(tools, FixtureInput());
        Assert.Null(again.ProjectPath);
        Assert.Contains("no se sobrescribe", Assert.Single(again.Errors).Message);
        Assert.Equal(stamp, File.GetLastWriteTimeUtc(result.ProjectPath!));
    }

    [Fact]
    public async Task Scenario2_AModuleWithAnIdentityTheCatalogDoesNotHaveIsReportedAndTheRestIsCreated()
    {
        // The identity of a real module with a product code that does not exist: the platform,
        // not this code, has to reject it (RxIOCsE_PROFILE_NOT_FOUND).
        var templates = new Dictionary<string, ModuleTemplate>(ModuleTemplateReader.FromFolder(LogixTools.SamplesFolder));
        templates["1756-IB99X"] = templates["1756-IB16D"] with { Catalog = "1756-IB99X", ProductCode = 9999 };
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine, templates);
        var input = FixtureInput();
        input.ProjectModel.ProjectName = "Modulo_Desconocido";
        input.ProjectModel.Modules.Add(new ModuleSpec { Slot = 5, CatalogRef = "1756-IB99X", Kind = "DI", Channels = 16 });
        input.ProjectModel.Tags.Add(new TagSpec { Name = "DI_016", Kind = "DI", Slot = 5, Channel = 0 });

        var result = await CreateAsync(tools, input);

        Assert.Empty(result.Errors);
        Assert.True(File.Exists(result.ProjectPath));
        Assert.Contains("module:1:1756-IB16D", result.Created);
        Assert.Contains("tags:5", result.Created);
        var module = Assert.Single(result.NotCreated);
        Assert.Equal("module:5:1756-IB99X", module.Item);
        Assert.Contains("RxIOCsE_PROFILE_NOT_FOUND", module.OriginalMessage);
    }

    // TESIS-TASK-C3-COMPILAR, scenario 1: the project create_project made compiles.
    [Fact]
    public async Task Compile_Scenario1_TheCreatedProjectCompilesWithoutErrors()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var input = FixtureInput();
        input.ProjectModel.ProjectName = "Compila_01";
        var created = await CreateAsync(tools, input);
        Assert.Empty(created.Errors);

        using var arguments = JsonDocument.Parse(ContractJson.Serialize(new CompileProjectInput { ProjectPath = created.ProjectPath! }));
        var json = await tools.CompileProjectAsync(arguments.RootElement);
        output.WriteLine("compile_project -> " + json);
        var compiled = ContractJson.Deserialize<CompileProjectResult>(json);

        Assert.True(compiled.Success);
        Assert.Empty(compiled.Errors);
        Assert.True(compiled.ElapsedS > 0);
    }

    // A second server process compiles a project it did not create: it has to open it first.
    [Fact]
    public async Task Compile_AProjectThatAnotherSessionCreatedIsOpenedAndCompiled()
    {
        string path;
        await using (var creator = LogixTools.CreateDefault(Console.Error.WriteLine))
        {
            var input = FixtureInput();
            input.ProjectModel.ProjectName = "Compila_02";
            path = (await CreateAsync(creator, input)).ProjectPath!;
        }

        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(new CompileProjectInput { ProjectPath = path }));
        var json = await tools.CompileProjectAsync(arguments.RootElement);
        output.WriteLine("compile_project -> " + json);

        Assert.True(ContractJson.Deserialize<CompileProjectResult>(json).Success);
    }

    internal static string RepoRoot()
    {
        var folder = new DirectoryInfo(AppContext.BaseDirectory);
        while (folder != null && !File.Exists(Path.Combine(folder.FullName, "PlcMcp.slnx")))
        {
            folder = folder.Parent;
        }
        return folder?.FullName ?? throw new InvalidOperationException("PlcMcp.slnx not found");
    }
}
