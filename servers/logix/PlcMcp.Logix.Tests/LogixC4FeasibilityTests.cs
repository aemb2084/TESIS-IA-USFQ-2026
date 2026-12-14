using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C4-FACTIBILIDAD: the partial-import file that replaces one rung of an AOI, without
/// Studio 5000.
/// </summary>
public class L5xAoiRungTests
{
    [Fact]
    public void GivenARungOfAnAoi_WhenItsImportFileIsWritten_ThenTheRungIsTheTargetInsideTheAoi()
    {
        var document = XDocument.Parse(L5xCall.AoiRungFile("Motor_Retardo", "XIC(Enclavado)TON(Retardo,?,?);", "Retardo de 8 s"));

        var rung = document.Descendants("Rung").Single();
        Assert.Equal("Target", (string?)rung.Attribute("Use"));
        Assert.Equal("XIC(Enclavado)TON(Retardo,?,?);", rung.Element("Text")!.Value);
        Assert.Equal("Retardo de 8 s", rung.Element("Comment")!.Value);
        Assert.Equal("Rung", (string?)document.Root!.Attribute("TargetType"));
        var aoi = document.Descendants("AddOnInstructionDefinition").Single();
        Assert.Equal(("Motor_Retardo", "Context"), ((string?)aoi.Attribute("Name"), (string?)aoi.Attribute("Use")));
        Assert.Equal(L5xLadderWriter.RoutineName, (string?)document.Descendants("Routine").Single().Attribute("Name"));
    }

    [Fact]
    public void GivenARungWithoutTitle_WhenItsImportFileIsWritten_ThenItHasNoComment()
    {
        var document = XDocument.Parse(L5xCall.AoiRungFile("Motor_Retardo", "NOP();", ""));

        Assert.Empty(document.Descendants("Comment"));
    }

    [Fact]
    public void GivenAnAoi_WhenTheRoutinePathIsAsked_ThenItPointsAtItsLogicRoutine()
    {
        Assert.Equal(
            "Controller/AddOnInstructionDefinitions/AddOnInstructionDefinition[@Name='Motor_Retardo']/Routines/Routine[@Name='Logic']",
            L5xCall.AoiRoutinePath("Motor_Retardo"));
    }
}

/// <summary>
/// TESIS-TASK-C4-FACTIBILIDAD, platform: what changes in a Studio 5000 V38 project when an AOI
/// that is already called is replaced, and when one rung is replaced. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C4Feasibility"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC4FeasibilityTests(ITestOutputHelper output)
{
    private const string Instance = "Motor_Retardo_01";

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 500)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {(json.Length > show ? json[..show] + "…" : json)}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private async Task<string> CreateProjectAsync(LogixTools tools, string name)
    {
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = name;
        input.WorkDir = LogixPlatformTests.Work;
        return (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input)).ProjectPath!;
    }

    private Task<CompileProjectResult> CompileAsync(LogixTools tools, string project) => CallAsync<CompileProjectResult>(
        "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1500);

    private Task<ImportBlockResult> ImportAsync(LogixTools tools, string project, LadderBlock block, bool overwrite) =>
        CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block, Overwrite = overwrite });

    private Task<ExportBlockResult> ExportAsync(LogixTools tools, string project, string block, string? program = null) =>
        CallAsync<ExportBlockResult>("export_block", tools.ExportBlockAsync,
            new ExportBlockInput { Platform = Platforms.Logix, ProjectPath = project, BlockName = block, Program = program }, 200);

    private async Task CallFromMainAsync(LogixTools tools, string project, LadderBlock block)
    {
        var call = new AddBlockCallInput
        {
            Platform = Platforms.Logix,
            ProjectPath = project,
            TargetBlock = L5xCall.MainRoutine,
            BlockName = block.Name,
            InstanceName = Instance,
        };
        call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
        call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
        call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
        Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, call)).Added);
    }

    private static async Task<List<string>> MainRungsAsync(LogixTools tools) =>
        XDocument.Parse(await tools.Blocks.ExportAsync(L5xCall.RoutinePath(L5xCall.MainProgram, L5xCall.MainRoutine)))
            .Descendants("Routine").First(routine => (string?)routine.Attribute("Use") == "Target").Descendants("Rung")
            .Select(rung => rung.Element("Text")!.Value.Trim()).ToList();

    /// <summary>The instance tag as Studio 5000 exports it: its data type and the members of its value.</summary>
    private static async Task<string> InstanceAsync(LogixTools tools)
    {
        var tag = XDocument.Parse(await tools.Blocks.ExportAsync($"Controller/Tags/Tag[@Name='{Instance}']"))
            .Descendants("Tag").First(candidate => (string?)candidate.Attribute("Name") == Instance);
        var members = tag.Descendants("DataValueMember").Where(member => member.Parent!.Name == "Structure" && member.Parent.Parent!.Name == "Data")
            .Select(member => (string?)member.Attribute("Name"));
        return $"{(string?)tag.Attribute("DataType")} [{string.Join(", ", members)}]";
    }

    private static LadderBlock Timer() => L5xLadderWriterTests.Fixture("temporizador");

    /// <summary>The four edits of the backlog over the block of three networks.</summary>
    private static IEnumerable<(string Label, bool ChangesInternals, LadderBlock Block)> Edits()
    {
        var preset = Timer();
        preset.Networks[1].Outputs[0].PresetMs = 8000;
        yield return ("a) otro preajuste", false, preset);

        var network = Timer();
        network.Networks[2].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
        yield return ("b) otra red", false, network);

        var variable = Timer();
        variable.Interface.Statics.Add(new LadderVariable { Name = "Listo", Type = LadderTypes.Bool });
        variable.Networks[2].Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "Listo" });
        yield return ("c) una variable interna más", true, variable);

        var timer = Timer();
        timer.Interface.Statics.Add(new LadderVariable { Name = "Retardo_Paro", Type = LadderTypes.Timer });
        timer.Interface.Statics.Add(new LadderVariable { Name = "Aviso", Type = LadderTypes.Bool });
        var extra = new LadderNetwork { Title = "Segundo retardo" };
        extra.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Enclavado" });
        extra.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo_Paro", PresetMs = 3000 });
        timer.Networks.Add(extra);
        var last = new LadderNetwork { Title = "Aviso" };
        last.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Retardo_Paro.Q" });
        last.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "Aviso" });
        timer.Networks.Add(last);
        yield return ("d) un temporizador más", true, timer);
    }

    // Scenarios 1 and 2: an AOI that is already called is replaced; the call and the instance tag.
    [Fact]
    public async Task C4Feasibility_Scenario1_2_ReplacingACalledAoiKeepsTheCallAndTheInstance()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C4_Factibilidad_Bloque");
        var block = Timer();
        Assert.True((await ImportAsync(tools, project, block, false)).Imported);
        await CallFromMainAsync(tools, project, block);
        Assert.True((await CompileAsync(tools, project)).Success);
        var rungs = await MainRungsAsync(tools);
        var instance = await InstanceAsync(tools);
        output.WriteLine($"MainRoutine: {string.Join(" | ", rungs)}");
        output.WriteLine($"instance tag before: {instance}");

        foreach (var edit in Edits())
        {
            output.WriteLine("=== " + edit.Label);
            var imported = await ImportAsync(tools, project, edit.Block, true);
            var compiled = await CompileAsync(tools, project);
            var instanceAfter = await InstanceAsync(tools);
            output.WriteLine($"{edit.Label}: imported {imported.Imported}, compiles {compiled.Success}, errors {compiled.Errors.Count}");
            output.WriteLine($"instance tag after: {instanceAfter}");

            Assert.True(imported.Imported, edit.Label);
            Assert.True(compiled.Success, edit.Label);
            Assert.Equal(rungs, await MainRungsAsync(tools));
            if (!edit.ChangesInternals)
            {
                Assert.Equal(instance, instanceAfter);
            }
            var read = await ExportAsync(tools, project, block.Name);
            Assert.Equal(edit.Block.Networks.Count, read.Networks.Count);
        }
    }

    // Scenarios 3 and 4: one rung is replaced; the others are identical.
    [Fact]
    public async Task C4Feasibility_Scenario3_4_ReplacingOneRungLeavesTheOthersIdentical()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C4_Factibilidad_Red");
        var block = Timer();
        Assert.True((await ImportAsync(tools, project, block, false)).Imported);
        await CallFromMainAsync(tools, project, block);
        Assert.True((await CompileAsync(tools, project)).Success);

        // Scenario 3: the second rung of the AOI (position 1, one rung replaced).
        var before = await ExportAsync(tools, project, block.Name);
        var edited = Timer();
        edited.Networks[1].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
        var text = L5xLadderWriter.RungText(edited.Networks[1], 2, new LadderSymbols(edited));
        var replaced = await tools.Blocks.ImportRungsAsync(
            L5xCall.AoiRoutinePath(block.Name), 1, 1, L5xCall.AoiRungFile(block.Name, text, edited.Networks[1].Title));
        output.WriteLine($"replace rung of the AOI: ok {replaced.Ok} {replaced.OriginalMessage}");
        Assert.True(replaced.Ok, replaced.OriginalMessage);
        await tools.Blocks.SaveAsync();
        Assert.True((await CompileAsync(tools, project)).Success);

        var after = await ExportAsync(tools, project, block.Name);
        Assert.Equal(3, after.Networks.Count);
        Assert.Equal(ContractJson.Serialize(before.Networks[0]), ContractJson.Serialize(after.Networks[0]));
        Assert.Equal(ContractJson.Serialize(before.Networks[2]), ContractJson.Serialize(after.Networks[2]));
        Assert.Equal(ContractJson.Serialize(edited.Networks[1]), ContractJson.Serialize(after.Networks[1].Network));

        // Scenario 4: MainRoutine has NOP and the call. The first rung becomes logic over
        // controller tags, and then that logic is replaced; the call must stay as it was.
        var main = await MainRungsAsync(tools);
        output.WriteLine($"MainRoutine before: {string.Join(" | ", main)}");
        var call = main[1];
        foreach (var logic in new[] { "XIC(DI_001)OTE(DO_000);", "XIO(DI_001)OTE(DO_000);" })
        {
            var rung = await tools.Blocks.ImportRungsAsync(
                L5xCall.RoutinePath(L5xCall.MainProgram, L5xCall.MainRoutine), 0, 1,
                L5xCall.RungFile(L5xCall.MainProgram, L5xCall.MainRoutine, logic));
            Assert.True(rung.Ok, rung.OriginalMessage);
            await tools.Blocks.SaveAsync();
            Assert.True((await CompileAsync(tools, project)).Success);
            var rungs = await MainRungsAsync(tools);
            output.WriteLine($"MainRoutine after {logic}: {string.Join(" | ", rungs)}");
            Assert.Equal([logic, call], rungs);
        }
        var read = await ExportAsync(tools, project, L5xCall.MainRoutine, L5xCall.MainProgram);
        Assert.Equal(NetworkStatus.Converted, read.Networks[0].Status);
        Assert.Equal(NetworkStatus.Unsupported, read.Networks[1].Status);
    }
}
