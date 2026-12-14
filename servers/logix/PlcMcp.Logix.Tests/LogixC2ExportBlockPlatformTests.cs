using System.Security.Cryptography;
using System.Text.Json;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-EXPORTAR-BLOQUE, platform: export_block of mcp-logix with Studio 5000 V38. The
/// existing project is the one of <c>PLC_C2_LOGIX_PROJECT</c>, read through a copy. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2ExportBlock"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC2ExportBlockPlatformTests(ITestOutputHelper output)
{
    private static readonly string[] Fixtures =
    [
        "arranque_paro", "temporizador", "contador", "comparacion", "aritmetica", "ramas_anidadas", "todas_las_instrucciones",
    ];

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 600)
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

    private Task<ExportBlockResult> ExportAsync(LogixTools tools, string project, string block, string? program = null, int show = 600) =>
        CallAsync<ExportBlockResult>("export_block", tools.ExportBlockAsync,
            new ExportBlockInput { Platform = Platforms.Logix, ProjectPath = project, BlockName = block, Program = program }, show);

    private static string Hash(string file) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))) + "|" + File.GetLastWriteTimeUtc(file).Ticks;

    // Scenario 1: every fixture imported with import_block comes back from Studio 5000 as the
    // same ladder_block.
    [Fact]
    public async Task C2ExportBlock_Scenario1_EveryImportedBlockComesBackEqualFromStudio5000()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C2_Exportar");
        var different = new List<string>();
        foreach (var block in Fixtures.Select(L5xLadderWriterTests.Fixture))
        {
            Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block })).Imported, block.Name);

            var exported = await ExportAsync(tools, project, block.Name, show: 200);

            // Logix has no TIME type (the writer declares DINT) and an initial value of zero or
            // false is the default and is not kept (see ReadSymbols.IsDefault).
            foreach (var variable in block.Interface.Inputs.Concat(block.Interface.Outputs).Concat(block.Interface.Statics))
            {
                variable.Type = variable.Type == LadderTypes.Time ? LadderTypes.DInt : variable.Type;
                variable.Initial = ReadSymbols.IsDefault(variable.Initial) ? null : variable.Initial;
            }
            var expected = ContractJson.Serialize(block);
            var actual = exported.Block == null ? "null" : ContractJson.Serialize(exported.Block);
            var converted = exported.Networks.Count(network => network.Status == NetworkStatus.Converted);
            output.WriteLine($"{block.Name}: {converted}/{exported.Networks.Count} rungs converted, equal to the imported block: {expected == actual}");
            foreach (var network in exported.Networks.Where(network => network.Status == NetworkStatus.Unsupported))
            {
                output.WriteLine($"  rung {network.Index} unsupported: {network.Reason} | {network.Source}");
            }
            if (expected != actual)
            {
                different.Add(block.Name);
                output.WriteLine("  expected: " + expected);
                output.WriteLine("  actual:   " + actual);
            }
            Assert.Empty(exported.Errors);
        }
        Assert.Empty(different);
    }

    // Scenario 2: a routine in structured text is returned unsupported with its text and without error.
    [Fact]
    public async Task C2ExportBlock_Scenario2_AStructuredTextRoutineIsUnsupportedWithItsText()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C2_Exportar_ST");
        var program = await tools.Blocks.ImportAsync("Controller/Programs", File.ReadAllText(Path.Combine(
            LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", "MainProgram_ST.L5X")));
        Assert.True(program.Ok, program.OriginalMessage);

        var exported = await ExportAsync(tools, project, "Escalar_ST", "MainProgram", show: 2000);
        var main = await ExportAsync(tools, project, "MainRoutine", show: 2000);

        Assert.Empty(exported.Errors);
        Assert.Equal((BlockKinds.Routine, "ST"), (exported.Kind, exported.Language));
        Assert.Null(exported.Block);
        var entry = Assert.Single(exported.Networks);
        Assert.Equal(NetworkStatus.Unsupported, entry.Status);
        Assert.Contains("IF Crudo < 0 THEN", entry.Source);
        Assert.Contains("END_IF;", entry.Source);
        // The Ladder routine that calls it: JSR is outside the model.
        Assert.Empty(main.Errors);
        Assert.Contains("JSR", Assert.Single(main.Networks).Reason);
    }

    // Scenario 3: the blocks of an existing project are exported from its copy; the original and
    // the list of blocks of the copy do not change.
    [Fact]
    public async Task C2ExportBlock_Scenario3_TheBlocksOfAnExistingProjectAreExportedFromItsCopy()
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
            new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(LogixPlatformTests.Work, "exportar-existente") });
        Assert.True(opened.Opened);
        var copy = opened.ProjectPath!;

        var converted = 0;
        var unsupported = 0;
        var empty = 0;
        string? program = null;
        foreach (var block in opened.Blocks)
        {
            if (block.Kind == BlockKinds.Program)
            {
                program = block.Name;
                continue;
            }
            var exported = await ExportAsync(tools, copy, block.Name, block.Kind == BlockKinds.Routine ? program : null, show: 4000);
            Assert.Empty(exported.Errors);
            converted += exported.Networks.Count(network => network.Status == NetworkStatus.Converted);
            unsupported += exported.Networks.Count(network => network.Status == NetworkStatus.Unsupported);
            empty += exported.Networks.Count(network => network.Status == NetworkStatus.Empty);
        }
        output.WriteLine($"existing project: {converted} rungs converted, {unsupported} unsupported, {empty} empty");

        var listed = await CallAsync<ListBlocksResult>("list_blocks", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Logix, ProjectPath = copy });
        Assert.Equal(opened.Blocks.Select(block => block.Name), listed.Blocks.Select(block => block.Name));
        Assert.Equal(before, Hash(source));
        Assert.True(converted + unsupported > 0);
    }

    // Scenario 4: a block that does not exist names the ones that do.
    [Fact]
    public async Task C2ExportBlock_Scenario4_AMissingBlockIsAStructuredErrorWithTheAvailableNames()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C2_Exportar_Errores");
        var block = L5xLadderWriterTests.Fixture("arranque_paro");
        Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Logix, ProjectPath = project, Block = block })).Imported);

        var missing = await ExportAsync(tools, project, "No_Existe");

        var error = Assert.Single(missing.Errors);
        Assert.Contains("No_Existe", error.Message);
        Assert.Contains(block.Name, error.Message);
        Assert.Null(missing.Kind);
    }
}
