using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-DOCUMENTAR-TAGS, platform: update_tags of mcp-logix with Studio 5000 V38. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~LogixUpdateTagsPlatformTests"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixUpdateTagsPlatformTests(ITestOutputHelper output)
{
    private static readonly string Work = Path.Combine(
        LogixPlatformTests.RepoRoot(), "eval", "work", "platform", "logix-tags-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 600)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {(json.Length > show ? json[..show] + "…" : json)}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private static async Task<XElement> TagAsync(LogixTools tools, string name) =>
        XDocument.Parse(await tools.Blocks.ExportAsync("Controller/Tags")).Descendants("Tag")
            .First(tag => (string?)tag.Attribute("Name") == name);

    // The description of a tag wired to a call is written; a new name is left to the engineer.
    [Fact]
    public async Task UpdateTags_TheDescriptionIsWrittenAndTheProjectCompilesInStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var create = LogixPlatformTests.FixtureInput();
        create.ProjectModel.ProjectName = "C5_Documentar_Tags";
        create.WorkDir = Path.Combine(Work, "proyecto");
        Directory.CreateDirectory(create.WorkDir);
        var project = (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, create)).ProjectPath!;
        var block = L5xLadderWriterTests.Fixture("temporizador");
        Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block })).Imported);
        var call = new AddBlockCallInput { Platform = Platforms.Logix, ProjectPath = project, TargetBlock = L5xCall.MainRoutine, BlockName = block.Name, InstanceName = block.Name + "_01" };
        call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
        call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
        call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
        Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, call)).Added);
        var before = await TagAsync(tools, "DI_000");

        var input = new UpdateTagsInput { Platform = Platforms.Logix, ProjectPath = project };
        input.Tags.Add(new TagUpdate { Name = "DI_000", NewName = "Motor_Retardo_01_Arranque", Comment = "Arranque de Motor_Retardo_01" });
        input.Tags.Add(new TagUpdate { Name = "DO_000", Comment = "Motor de Motor_Retardo_01" });
        var updated = await CallAsync<UpdateTagsResult>("update_tags", tools.UpdateTagsAsync, input, 1500);

        Assert.Empty(updated.Errors);
        Assert.Equal(new[] { "DI_000", "DO_000" }, updated.Updated.Select(tag => tag.Name));
        Assert.All(updated.Updated, tag => Assert.True(tag.Commented && !tag.Renamed));
        Assert.Equal("DI_000", Assert.Single(updated.NotUpdated).Name);

        var after = await TagAsync(tools, "DI_000");
        Assert.Equal("Arranque de Motor_Retardo_01", after.Element("Description")!.Value.Trim());
        // The tag is the same alias as before: only its description changed.
        Assert.Equal((string?)before.Attribute("AliasFor"), (string?)after.Attribute("AliasFor"));
        Assert.Equal("Motor de Motor_Retardo_01", (await TagAsync(tools, "DO_000")).Element("Description")!.Value.Trim());
        var compiled = await CallAsync<CompileProjectResult>(
            "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1200);
        Assert.True(compiled.Success);
        output.WriteLine("descriptions written; DI_000 keeps its alias; the name is a manual instruction: "
            + updated.NotUpdated[0].ManualInstruction);
    }
}
