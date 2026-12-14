using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-IMPORTAR-BLOQUE, platform: the tools of mcp-logix against Studio 5000 V38. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Tools"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC5ToolsPlatformTests(ITestOutputHelper output)
{
    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {json}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private static async Task<string> CreateProjectAsync(LogixTools tools, string name)
    {
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = name;
        input.WorkDir = LogixPlatformTests.Work;
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var created = ContractJson.Deserialize<CreateProjectResult>(await tools.CreateProjectAsync(arguments.RootElement));
        Assert.Empty(created.Errors);
        return created.ProjectPath!;
    }

    private static List<string> Rungs(string exported) => XDocument.Parse(exported).Descendants("Routine")
        .First(routine => (string?)routine.Attribute("Use") == "Target").Descendants("Rung")
        .Select(rung => rung.Element("Text")!.Value.Trim()).ToList();

    // Scenarios 1, 3 and 4: imported, called, compiled; an existing AOI is kept; the routine only grows.
    [Fact]
    public async Task C5Tools_Scenario1_3_4_AnAoiIsImportedCalledAndCompiledInStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C5_Herramientas");
        var block = L5xLadderWriterTests.Fixture("temporizador");
        var import = new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block, Overwrite = false };

        var imported = await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync, import);
        Assert.Empty(imported.Errors);
        Assert.True(imported.Imported);

        // Scenario 3: the AOI exists now.
        var again = await CallAsync<ImportBlockResult>("import_block (again)", tools.ImportBlockAsync, import);
        Assert.False(again.Imported);
        Assert.Contains("ya existe", Assert.Single(again.Errors).Message);

        AddBlockCallInput Call(string instance)
        {
            var call = new AddBlockCallInput
            {
                Platform = Platforms.Logix,
                ProjectPath = project,
                TargetBlock = "MainRoutine",
                BlockName = block.Name,
                InstanceName = instance,
            };
            call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
            call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
            call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
            return call;
        }

        // The project the SDK created has no program: the first call creates it.
        var first = await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, Call(block.Name + "_01"));
        Assert.Empty(first.Errors);
        Assert.True(first.Added);
        Assert.Equal(1, first.Network);
        Assert.Equal(["task:MainTask", "program:MainProgram", "routine:MainRoutine", "instance:" + block.Name + "_01"], first.Created);
        var before = Rungs(await tools.Blocks.ExportAsync(L5xCall.RoutinePath("MainProgram", "MainRoutine")));

        // Scenario 4: a second call on a routine that already has rungs leaves them identical.
        var second = await CallAsync<AddBlockCallResult>("add_block_call (second)", tools.AddBlockCallAsync, Call(block.Name + "_02"));
        Assert.True(second.Added);
        Assert.Equal(2, second.Network);
        Assert.Equal(["instance:" + block.Name + "_02"], second.Created);
        var after = Rungs(await tools.Blocks.ExportAsync(L5xCall.RoutinePath("MainProgram", "MainRoutine")));
        output.WriteLine("rungs: " + string.Join(" | ", after));
        Assert.Equal(before.Count + 1, after.Count);
        Assert.Equal(before, after.Take(before.Count));
        Assert.Equal($"{block.Name}({block.Name}_02,DI_000,DI_001,DO_000);", after.Last());

        var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
        Assert.True(compiled.Success);
        Assert.Empty(compiled.Errors);

        var listed = await CallAsync<ListBlocksResult>("list_blocks", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Logix, ProjectPath = project });
        Assert.Contains(listed.Blocks, item => item.Name == "MainProgram" && item.Kind == BlockKinds.Program);
        Assert.Contains(listed.Blocks, item => item.Name == "MainRoutine" && item.Kind == BlockKinds.Routine && item.Language == "RLL");
        Assert.Contains(listed.Blocks, item => item.Name == block.Name && item.Kind == BlockKinds.Aoi);

        // Replacing an AOI that is already called, with the engineer's confirmation.
        import.Overwrite = true;
        var replaced = await CallAsync<ImportBlockResult>("import_block (overwrite)", tools.ImportBlockAsync, import);
        Assert.True(replaced.Imported);
        Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project })).Success);
    }

    // Scenario 2: a block that passes the contract and fails to compile comes back structured.
    [Fact]
    public async Task C5Tools_Scenario2_ARealCompilerErrorComesBackStructured()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C5_Error_Real");
        var block = L5xLadderWriterTests.Fixture("arranque_paro");
        // A coil on a REAL: the contract accepts it (only the verifier of mcp-dominio would not).
        block.Interface.Outputs.Add(new LadderVariable { Name = "Velocidad", Type = LadderTypes.Real });
        block.Networks.Add(new LadderNetwork { Title = "Red con error" });
        block.Networks[1].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Arranque" });
        block.Networks[1].Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "Velocidad" });

        var imported = await CallAsync<ImportBlockResult>(
            "import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block, Overwrite = false });
        var compiled = await CallAsync<CompileProjectResult>(
            "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });

        // Either the importer or the compiler rejects it; the error is structured in both cases.
        var errors = imported.Errors.Concat(compiled.Errors).ToList();
        Assert.NotEmpty(errors);
        Assert.All(errors, error => Assert.Equal(Platforms.Logix, error.Platform));
        Assert.All(errors, error => Assert.NotEmpty(error.OriginalMessage));
        Assert.False(compiled.Success && imported.Imported);
    }
}
