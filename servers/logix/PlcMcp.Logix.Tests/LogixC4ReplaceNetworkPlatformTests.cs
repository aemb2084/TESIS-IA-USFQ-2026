using System.Security.Cryptography;
using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C4-REEMPLAZAR-RED, platform: replace_network of mcp-logix with Studio 5000 V38. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C4ReplaceNetwork"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC4ReplaceNetworkPlatformTests(ITestOutputHelper output)
{
    private static readonly string Work = Path.Combine(
        LogixPlatformTests.RepoRoot(), "eval", "work", "platform", "logix-red-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 400)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {(json.Length > show ? json[..show] + "…" : json)}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private async Task<string> CreateAsync(LogixTools tools, string name, string folder)
    {
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = name;
        input.WorkDir = Path.Combine(Work, folder);
        Directory.CreateDirectory(input.WorkDir);
        return (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input)).ProjectPath!;
    }

    private Task<CompileProjectResult> CompileAsync(LogixTools tools, string project) => CallAsync<CompileProjectResult>(
        "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1200);

    private Task<ExportBlockResult> ExportAsync(LogixTools tools, string project, string block, string? program = null) =>
        CallAsync<ExportBlockResult>("export_block", tools.ExportBlockAsync,
            new ExportBlockInput { Platform = Platforms.Logix, ProjectPath = project, BlockName = block, Program = program }, 160);

    private Task<ReplaceNetworkResult> ReplaceAsync(LogixTools tools, string project, string block, int index, LadderNetwork network) =>
        CallAsync<ReplaceNetworkResult>("replace_network", tools.ReplaceNetworkAsync,
            new ReplaceNetworkInput { Platform = Platforms.Logix, ProjectPath = project, BlockName = block, Index = index, Network = network }, 900);

    private static async Task<List<string>> MainRungsAsync(LogixTools tools) =>
        XDocument.Parse(await tools.Blocks.ExportAsync(L5xCall.RoutinePath(L5xCall.MainProgram, L5xCall.MainRoutine)))
            .Descendants("Routine").First(routine => (string?)routine.Attribute("Use") == "Target").Descendants("Rung")
            .Select(rung => rung.Element("Text")!.Value.Trim()).ToList();

    private static string Hash(string file) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))) + "|" + File.GetLastWriteTimeUtc(file).Ticks;

    // The preset stays at 5 s: in Studio 5000 a rung cannot change it (it is the value of the tag).
    private static LadderNetwork Delay(int preset = 5000)
    {
        var network = new LadderNetwork { Title = "Retardo con paro" };
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Enclavado" });
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
        network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo", PresetMs = preset });
        return network;
    }

    private static LadderNetwork TagLogic()
    {
        var network = new LadderNetwork { Title = "Permiso" };
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "DI_001" });
        network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "DO_000" });
        return network;
    }

    // Scenarios 1, 2 and 4 on one project: an AOI of three rungs called from MainRoutine.
    [Fact]
    public async Task C4ReplaceNetwork_Scenario1_2_4_OnlyTheRungAskedForChangesInStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateAsync(tools, "C4_Reemplazar_Red", "proyecto");
        var block = L5xLadderWriterTests.Fixture("temporizador");
        Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block })).Imported);
        var call = new AddBlockCallInput { Platform = Platforms.Logix, ProjectPath = project, TargetBlock = L5xCall.MainRoutine, BlockName = block.Name, InstanceName = block.Name + "_01" };
        call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
        call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
        call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
        Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, call)).Added);
        Assert.True((await CompileAsync(tools, project)).Success);

        // Scenario 1: the second rung of the AOI (index 1).
        var before = await ExportAsync(tools, project, block.Name);
        var replaced = await ReplaceAsync(tools, project, block.Name, 1, Delay());
        Assert.Empty(replaced.Errors);
        Assert.True(replaced.Replaced);
        Assert.True((await CompileAsync(tools, project)).Success);
        var after = await ExportAsync(tools, project, block.Name);
        Assert.Equal(3, after.Networks.Count);
        Assert.Equal(ContractJson.Serialize(before.Networks[0]), ContractJson.Serialize(after.Networks[0]));
        Assert.Equal(ContractJson.Serialize(before.Networks[2]), ContractJson.Serialize(after.Networks[2]));
        Assert.Equal(ContractJson.Serialize(Delay()), ContractJson.Serialize(after.Networks[1].Network));
        output.WriteLine("AOI: rung 1 replaced, rungs 0 and 2 equal, project compiles");

        // The preset cannot change with a rung: rejected before touching Studio 5000.
        var preset = await ReplaceAsync(tools, project, block.Name, 1, Delay(8000));
        Assert.False(preset.Replaced);
        Assert.Contains("import_block", Assert.Single(preset.Errors).Message);

        // Scenario 2: MainRoutine has NOP and the call (outside the model).
        var rungs = await MainRungsAsync(tools);
        output.WriteLine("MainRoutine before: " + string.Join(" | ", rungs));
        var inMain = await ReplaceAsync(tools, project, L5xCall.MainRoutine, 0, TagLogic());
        Assert.Empty(inMain.Errors);
        Assert.True((await CompileAsync(tools, project)).Success);
        var rungsAfter = await MainRungsAsync(tools);
        output.WriteLine("MainRoutine after: " + string.Join(" | ", rungsAfter));
        Assert.Equal(["XIO(DI_001)OTE(DO_000);", rungs[1]], rungsAfter);
        var main = await ExportAsync(tools, project, L5xCall.MainRoutine, L5xCall.MainProgram);
        Assert.Equal(ContractJson.Serialize(TagLogic()), ContractJson.Serialize(main.Networks[0].Network));
        Assert.Equal(NetworkStatus.Unsupported, main.Networks[1].Status);

        // Scenario 4: an index that does not exist changes nothing.
        var missing = await ReplaceAsync(tools, project, block.Name, 9, Delay());
        Assert.False(missing.Replaced);
        Assert.Contains("0, 1, 2", Assert.Single(missing.Errors).Message);
        var untouched = await ExportAsync(tools, project, block.Name);
        Assert.Equal(ContractJson.Serialize(after.Networks), ContractJson.Serialize(untouched.Networks));
    }

    // Scenario 3: on the copy of an existing project the original keeps hash and date.
    [Fact]
    public async Task C4ReplaceNetwork_Scenario3_TheOriginalOfAnExistingProjectKeepsHashAndDate()
    {
        string source;
        var block = L5xLadderWriterTests.Fixture("temporizador");
        await using (var owner = LogixTools.CreateDefault(Console.Error.WriteLine))
        {
            source = await CreateAsync(owner, "Planta_Existente", "planta");
            Assert.True((await CallAsync<ImportBlockResult>("import_block", owner.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = source, Block = block })).Imported);
        }
        var before = Hash(source);

        await using (var tools = LogixTools.CreateDefault(Console.Error.WriteLine))
        {
            var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
                new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(Work, "trabajo") });
            Assert.True(opened.Opened);
            var copy = opened.ProjectPath!;

            var replaced = await ReplaceAsync(tools, copy, block.Name, 1, Delay());
            Assert.Empty(replaced.Errors);
            Assert.True((await CompileAsync(tools, copy)).Success);
            var after = await ExportAsync(tools, copy, block.Name);
            Assert.Equal(ContractJson.Serialize(Delay()), ContractJson.Serialize(after.Networks[1].Network));
        }
        Assert.Equal(before, Hash(source));
        output.WriteLine("original: the same hash and date");
    }
}
