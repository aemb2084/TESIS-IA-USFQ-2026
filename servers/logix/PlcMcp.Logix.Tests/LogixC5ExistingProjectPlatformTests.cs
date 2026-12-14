using System.Security.Cryptography;
using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-PROYECTO-EXISTENTE, platform: a block is added to an existing Studio 5000 V38
/// project through a copy. The "existing" project is this project's own: it is created here with
/// previous logic, closed, and then treated as the engineer's. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Existing"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC5ExistingProjectPlatformTests(ITestOutputHelper output)
{
    private static readonly string Work = Path.Combine(
        LogixPlatformTests.RepoRoot(), "eval", "work", "platform", "logix-existente-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {(json.Length > 700 ? json[..700] + "…" : json)}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private static AddBlockCallInput Call(string project, string block)
    {
        var call = new AddBlockCallInput
        {
            Platform = Platforms.Logix,
            ProjectPath = project,
            TargetBlock = "MainRoutine",
            BlockName = block,
            InstanceName = block + "_01",
        };
        call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
        call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
        call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
        return call;
    }

    private static string Hash(string file) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))) + "|" + File.GetLastWriteTimeUtc(file).Ticks;

    private static async Task<List<string>> Rungs(LogixTools tools, string routine) =>
        XDocument.Parse(await tools.Blocks.ExportAsync(L5xCall.RoutinePath("MainProgram", routine)))
            .Descendants("Routine").First(element => (string?)element.Attribute("Use") == "Target")
            .Descendants("Rung").Select(rung => rung.Element("Text")!.Value.Trim()).ToList();

    private static async Task<string> Aoi(LogixTools tools, string name) =>
        XDocument.Parse(await tools.Blocks.ExportAsync($"Controller/AddOnInstructionDefinitions/AddOnInstructionDefinition[@Name='{name}']"))
            .Descendants("AddOnInstructionDefinition").First(element => (string?)element.Attribute("Use") == "Target")
            .Element("Routines")!.ToString();

    // Scenarios 1 and 2: the original keeps its hash and date; in the copy only the new AOI and
    // one new rung of MainRoutine appear.
    [Fact]
    public async Task C5Existing_Scenario1_2_TheOriginalIsUntouchedAndOnlyTheNewLogicChanges()
    {
        Directory.CreateDirectory(Work);
        // The engineer's project: created here, with an AOI and its call, then closed.
        string source;
        await using (var owner = LogixTools.CreateDefault(Console.Error.WriteLine))
        {
            var input = LogixPlatformTests.FixtureInput();
            input.ProjectModel.ProjectName = "Planta_Existente";
            input.WorkDir = Path.Combine(Work, "planta");
            Directory.CreateDirectory(input.WorkDir);
            source = (await CallAsync<CreateProjectResult>("create_project", owner.CreateProjectAsync, input)).ProjectPath!;
            var previous = L5xLadderWriterTests.Fixture("arranque_paro");
            Assert.True((await CallAsync<ImportBlockResult>("import_block", owner.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = source, Block = previous })).Imported);
            Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", owner.AddBlockCallAsync, Call(source, previous.Name))).Added);
            Assert.True((await CallAsync<CompileProjectResult>("compile_project", owner.CompileProjectAsync, new CompileProjectInput { ProjectPath = source })).Success);

            // Scenario 4, measured: the project is still open in the session that created it.
            var whileOpen = await CallAsync<OpenProjectCopyResult>("open_project_copy (project open)", owner.OpenProjectCopyAsync,
                new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(Work, "abierto") });
            output.WriteLine("with the project open in the SDK session: opened=" + whileOpen.Opened + " "
                + string.Join(" | ", whileOpen.Errors.Select(error => error.Message + " «" + error.OriginalMessage + "»")));
            output.WriteLine("files next to the open project: " + string.Join(", ", Directory.GetFiles(Path.GetDirectoryName(source)!).Select(Path.GetFileName)));
        }

        var before = Hash(source);

        await using (var tools = LogixTools.CreateDefault(Console.Error.WriteLine))
        {
            var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
                new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(Work, "trabajo") });
            Assert.Empty(opened.Errors);
            Assert.True(opened.Opened);
            var copy = opened.ProjectPath!;
            Assert.NotEqual(source, copy);
            Assert.StartsWith(Path.Combine(Work, "trabajo"), copy);
            Assert.Equal("1756-L85E", opened.Controller);
            Assert.Contains(opened.Blocks, block => block.Name == "MainRoutine" && block.Kind == BlockKinds.Routine);
            Assert.Contains(opened.Blocks, block => block.Name == "Motor_Arranque_Paro" && block.Kind == BlockKinds.Aoi);

            var rungsBefore = await Rungs(tools, "MainRoutine");
            var oldAoiBefore = await Aoi(tools, "Motor_Arranque_Paro");

            var added = L5xLadderWriterTests.Fixture("temporizador");
            Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = copy, Block = added })).Imported);
            var call = await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, Call(copy, added.Name));
            Assert.True(call.Added);
            Assert.Equal(["instance:" + added.Name + "_01"], call.Created);
            Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = copy })).Success);

            // Scenario 2: nothing collateral.
            var rungsAfter = await Rungs(tools, "MainRoutine");
            output.WriteLine("rungs: " + string.Join(" | ", rungsAfter));
            Assert.Equal(rungsBefore.Count + 1, rungsAfter.Count);
            Assert.Equal(rungsBefore, rungsAfter.Take(rungsBefore.Count));
            Assert.Equal(oldAoiBefore, await Aoi(tools, "Motor_Arranque_Paro"));
            var listed = await CallAsync<ListBlocksResult>("list_blocks", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Logix, ProjectPath = copy });
            Assert.Equal(
                opened.Blocks.Select(block => block.Name).Append(added.Name).Order(),
                listed.Blocks.Select(block => block.Name).Order());
        }

        // Scenario 1: the original keeps its hash and its date.
        Assert.Equal(before, Hash(source));
    }

    // Scenario 3: a file Studio 5000 cannot open leaves no copy behind.
    [Fact]
    public async Task C5Existing_Scenario3_AFileStudio5000CannotOpenIsRejectedAndNoCopyIsLeft()
    {
        var folder = Path.Combine(Work, "ajeno");
        Directory.CreateDirectory(folder);
        var source = Path.Combine(folder, "No_Es_Un_Proyecto.ACD");
        await File.WriteAllTextAsync(source, "no es un proyecto real");
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);

        var result = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
            new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(Work, "trabajo-ajeno") });

        Assert.False(result.Opened);
        Assert.Null(result.ProjectPath);
        Assert.NotEmpty(Assert.Single(result.Errors).Message);
        Assert.False(Directory.Exists(Path.Combine(Work, "trabajo-ajeno")) && Directory.EnumerateFileSystemEntries(Path.Combine(Work, "trabajo-ajeno")).Any());
        Assert.True(File.Exists(source));
    }
}
