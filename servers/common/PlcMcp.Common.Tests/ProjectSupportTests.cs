using System.Text.Json;
using Json.Schema;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Mcp;
using PlcMcp.Common.Projects;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C1-CREAR-PROYECTO: what mcp-tia and mcp-logix share to expose create_project.
/// </summary>
public class ProjectSupportTests
{
    private static string Fixture(string schema, string name) =>
        File.ReadAllText(Path.Combine(RepoRoot(), "schemas", "fixtures", schema, "valid", name + ".json"));

    // ---------------------------------------------------------------- tool schemas

    [Theory]
    [InlineData("tia")]
    [InlineData("logix")]
    public void TheToolInputSchemaIsSelfContainedAndAcceptsTheContractFixtures(string fixture)
    {
        var bundled = ContractSchemas.ToolInput("create_project");
        var text = bundled.GetRawText();
        Assert.DoesNotContain("$ref", text);

        var schema = JsonSchema.FromText(text);
        using var instance = JsonDocument.Parse(Fixture("create_project.input", fixture));
        Assert.True(schema.Evaluate(instance.RootElement).IsValid);
    }

    [Fact]
    public void TheCompileToolInputSchemaAcceptsTheContractFixture()
    {
        var schema = JsonSchema.FromText(ContractSchemas.ToolInput("compile_project").GetRawText());
        using var instance = JsonDocument.Parse(Fixture("compile_project.input", "ruta"));
        Assert.True(schema.Evaluate(instance.RootElement).IsValid);
    }

    [Fact]
    public void AnUnknownToolSchemaIsAnError() =>
        Assert.Throws<KeyNotFoundException>(() => ContractSchemas.ToolInput("no_such_tool"));

    // ---------------------------------------------------------------- project target

    [Fact]
    public void ATiaProjectLivesInItsOwnFolderAndALogixProjectIsOneFile()
    {
        Assert.Equal(Path.Combine("W", "P1", "P1.ap20"), ProjectTarget.PathFor(Platforms.Tia, "W", "P1"));
        Assert.Equal(Path.Combine("W", "P1.ACD"), ProjectTarget.PathFor(Platforms.Logix, "W", "P1"));
    }

    [Fact]
    public void Scenario3_AnExistingProjectIsFoundOnBothPlatforms()
    {
        var work = Directory.CreateTempSubdirectory("plcmcp-").FullName;
        try
        {
            Assert.Null(ProjectTarget.FindExisting(Platforms.Tia, work, "P1"));
            Assert.Null(ProjectTarget.FindExisting(Platforms.Logix, work, "P1"));

            Directory.CreateDirectory(Path.Combine(work, "P1"));
            File.WriteAllText(Path.Combine(work, "P1", "P1.ap20"), "x");
            File.WriteAllText(Path.Combine(work, "P1.ACD"), "x");

            Assert.Equal(Path.Combine(work, "P1"), ProjectTarget.FindExisting(Platforms.Tia, work, "P1"));
            Assert.Equal(Path.Combine(work, "P1.ACD"), ProjectTarget.FindExisting(Platforms.Logix, work, "P1"));
        }
        finally
        {
            Directory.Delete(work, true);
        }
    }

    [Fact]
    public void Scenario3_TheExistingProjectErrorUsesTheCommonFormat()
    {
        var error = ProjectErrors.AlreadyExists(Platforms.Logix, @"D:\w\P1.ACD");
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.Equal(PlcErrorKind.Other, error.Kind);
        Assert.Contains("no se sobrescribe", error.Message);
        Assert.Contains("P1.ACD", error.Message);
    }

    // ---------------------------------------------------------------- reading the input

    [Fact]
    public void TheInputOfTheOtherPlatformIsRejected()
    {
        using var arguments = JsonDocument.Parse(Fixture("create_project.input", "logix"));
        var read = CreateProjectInputReader.Read(arguments.RootElement, Platforms.Tia);
        Assert.Null(read.Input);
        var error = Assert.Single(read.Errors);
        Assert.Equal(Platforms.Tia, error.Platform);
        Assert.Contains("logix", error.Message);
    }

    [Fact]
    public void AnInputWithoutAModelIsRejectedAsDataNotAsAnException()
    {
        using var arguments = JsonDocument.Parse("""{"work_dir": "W"}""");
        var read = CreateProjectInputReader.Read(arguments.RootElement, Platforms.Logix);
        Assert.Null(read.Input);
        Assert.NotEmpty(read.Errors);
    }

    [Fact]
    public void AValidInputIsRead()
    {
        using var arguments = JsonDocument.Parse(Fixture("create_project.input", "tia"));
        var read = CreateProjectInputReader.Read(arguments.RootElement, Platforms.Tia);
        Assert.Empty(read.Errors);
        Assert.Equal("Mezcladora_01", read.Input!.ProjectModel.ProjectName);
        Assert.Equal(2, read.Input.ProjectModel.Modules.Count);
    }

    [Fact]
    public void ATagOnASlotWithoutModuleIsRejected()
    {
        var input = ContractJson.Deserialize<CreateProjectInput>(Fixture("create_project.input", "tia"));
        input.ProjectModel.Tags[0].Slot = 9;
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var read = CreateProjectInputReader.Read(arguments.RootElement, Platforms.Tia);
        Assert.Null(read.Input);
        Assert.Contains("DI_000", Assert.Single(read.Errors).Message);
    }

    // ---------------------------------------------------------------- tool registry

    [Fact]
    public async Task TheRegistryListsAndCallsTools()
    {
        var registry = new ToolRegistry();
        registry.Add(new ToolDefinition(
            "create_project",
            "Create a project.",
            ContractSchemas.ToolInput("create_project"),
            (arguments, _) => Task.FromResult("""{"echo":""" + arguments.GetRawText() + "}")));

        Assert.Equal("create_project", Assert.Single(registry.Tools).Name);
        using var arguments = JsonDocument.Parse("""{"a":1}""");
        var outcome = await registry.CallAsync("create_project", arguments.RootElement, CancellationToken.None);
        Assert.False(outcome.IsError);
        Assert.Equal("""{"echo":{"a":1}}""", outcome.Json);
    }

    [Fact]
    public async Task AnUnknownToolOrAFailingToolComesBackAsAnErrorResult()
    {
        var registry = new ToolRegistry();
        registry.Add(new ToolDefinition(
            "boom", "Fails.", ContractSchemas.ToolInput("create_project"),
            (_, _) => throw new InvalidOperationException("secret-free failure")));
        using var arguments = JsonDocument.Parse("{}");

        var unknown = await registry.CallAsync("nope", arguments.RootElement, CancellationToken.None);
        Assert.True(unknown.IsError);

        var failed = await registry.CallAsync("boom", arguments.RootElement, CancellationToken.None);
        Assert.True(failed.IsError);
        Assert.Contains("InvalidOperationException", failed.Json);
    }

    private static string RepoRoot()
    {
        var folder = new DirectoryInfo(AppContext.BaseDirectory);
        while (folder != null && !File.Exists(Path.Combine(folder.FullName, "PlcMcp.slnx")))
        {
            folder = folder.Parent;
        }
        return folder?.FullName ?? throw new InvalidOperationException("PlcMcp.slnx not found");
    }
}
