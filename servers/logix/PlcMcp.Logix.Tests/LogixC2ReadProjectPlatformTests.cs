using System.Security.Cryptography;
using System.Text.Json;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-LEER-ESTRUCTURA, platform: read_project of mcp-logix with Studio 5000 V38. The
/// existing project is the one of <c>PLC_C2_LOGIX_PROJECT</c>, read through a copy. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2ReadProject"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC2ReadProjectPlatformTests(ITestOutputHelper output)
{
    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {json}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private Task<ReadProjectResult> ReadAsync(LogixTools tools, string project) => CallAsync<ReadProjectResult>(
        "read_project", tools.ReadProjectAsync, new ReadProjectInput { Platform = Platforms.Logix, ProjectPath = project });

    private static string Hash(string file) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))) + "|" + File.GetLastWriteTimeUtc(file).Ticks;

    // Scenarios 1 and 2: what create_project and import_block wrote is what read_project reads.
    [Fact]
    public async Task C2ReadProject_Scenario1_2_ACreatedProjectIsReadBackWithTheInterfaceOfItsBlock()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var input = LogixPlatformTests.FixtureInput();
        var model = input.ProjectModel;
        model.ProjectName = "C2_Leer";
        input.WorkDir = LogixPlatformTests.Work;
        var project = (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input)).ProjectPath!;
        var block = L5xLadderWriterTests.Fixture("temporizador");
        Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block })).Imported);

        var read = await ReadAsync(tools, project);

        Assert.Empty(read.Errors);
        Assert.Equal(model.ProjectName, read.Controller!.Name);
        Assert.Equal(model.Controller.CatalogRef, read.Controller.CatalogRef);
        Assert.Equal(model.Controller.Firmware, read.Controller.Firmware);
        Assert.Equal(model.Controller.Ip, read.Controller.Ip);
        Assert.Equal(model.Modules.Select(module => (module.Slot, module.CatalogRef)), read.Modules.Select(module => (module.Slot, module.CatalogRef)));
        Assert.Equal(model.Tags.Select(tag => tag.Name).OrderBy(name => name), read.Tags.Select(tag => tag.Name).OrderBy(name => name));
        Assert.All(read.Tags, tag => Assert.StartsWith("Local:", tag.Address));
        var aoi = read.Blocks.Single(candidate => candidate.Name == block.Name);
        Assert.Equal(BlockKinds.Aoi, aoi.Kind);
        Assert.Equal(block.Interface.Inputs.Select(variable => variable.Name), aoi.Interface!.Inputs.Select(variable => variable.Name));
        Assert.Equal(block.Interface.Outputs.Select(variable => variable.Name), aoi.Interface.Outputs.Select(variable => variable.Name));
        Assert.Equal(block.Interface.Statics.Select(variable => variable.Name), aoi.Interface.Statics.Select(variable => variable.Name));
    }

    // Scenario 3: an existing project is read through its copy and the original is untouched.
    [Fact]
    public async Task C2ReadProject_Scenario3_AnExistingProjectIsReadFromItsCopy()
    {
        var source = Environment.GetEnvironmentVariable(LogixC2FeasibilityTests.HandmadeVariable);
        if (string.IsNullOrEmpty(source) || !File.Exists(source))
        {
            output.WriteLine($"OMITTED: {LogixC2FeasibilityTests.HandmadeVariable} does not point to a project.");
            return;
        }
        var before = Hash(source);
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
            new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(LogixPlatformTests.Work, "leer-existente") });
        Assert.True(opened.Opened);

        var read = await ReadAsync(tools, opened.ProjectPath!);

        Assert.Empty(read.Errors);
        Assert.Equal(opened.Controller, read.Controller!.CatalogRef);
        Assert.Equal(opened.Blocks.Select(block => block.Name), read.Blocks.Select(block => block.Name));
        Assert.Equal(before, Hash(source));
    }

    // Scenario 4: a path that does not exist and a file Studio 5000 cannot open.
    [Fact]
    public async Task C2ReadProject_Scenario4_WhatCannotBeOpenedIsAStructuredError()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var missing = await ReadAsync(tools, Path.Combine(LogixPlatformTests.Work, "No_Existe.ACD"));
        Assert.Contains("No_Existe", Assert.Single(missing.Errors).Message);
        Assert.Null(missing.Controller);

        var fake = Path.Combine(LogixPlatformTests.Work, "Falso.ACD");
        await File.WriteAllTextAsync(fake, "no es un proyecto");
        var broken = await ReadAsync(tools, fake);
        var error = Assert.Single(broken.Errors);
        Assert.NotEmpty(error.OriginalMessage);
        Assert.Null(broken.Controller);
    }
}
