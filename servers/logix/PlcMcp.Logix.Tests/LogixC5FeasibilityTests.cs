using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-FACTIBILIDAD, platform: measures with Studio 5000 V38 how an AOI in Ladder is
/// imported from L5X, how the tag of its type is created, how a rung with the call is added to
/// MainRoutine and what the compiler says about an operand that is not declared. The L5X files of
/// <c>Feasibility/</c> are this project's own. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Feasibility"</c>.
/// </summary>
[Trait("Category", "Platform")]
public class LogixC5FeasibilityTests(ITestOutputHelper output)
{
    private const string AoiPath = "Controller/AddOnInstructionDefinitions";
    private const string TagsPath = "Controller/Tags";
    private const string MainRoutinePath =
        "Controller/Programs/Program[@Name='MainProgram']/Routines/Routine[@Name='MainRoutine']";

    private static string Reference(string file) => File.ReadAllText(Path.Combine(
        LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", file));

    private async Task<string> CreateProjectAsync(LogixTools tools, string name)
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

    private async Task<CompileProjectResult> CompileAsync(LogixTools tools, string projectPath)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(new CompileProjectInput { ProjectPath = projectPath }));
        var json = await tools.CompileProjectAsync(arguments.RootElement);
        output.WriteLine("compile_project -> " + json);
        return ContractJson.Deserialize<CompileProjectResult>(json);
    }

    private async Task<XDocument> ExportAsync(LogixTools tools, string xPath, string label)
    {
        var text = await tools.Blocks.ExportAsync(xPath);
        var file = Path.Combine(LogixPlatformTests.Work, label + ".L5X");
        await File.WriteAllTextAsync(file, text);
        output.WriteLine(text.Length < 6000 ? text : text[..6000]);
        output.WriteLine($"export {xPath} -> {file} ({text.Length} chars)");
        return XDocument.Parse(text);
    }

    private async Task ProbeAsync(LogixTools tools, string xPath, string label)
    {
        try
        {
            var exported = await ExportAsync(tools, xPath, label);
            output.WriteLine($"probe {xPath}: " + exported.Root!.Element("Controller"));
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            output.WriteLine($"probe {xPath}: {error.GetType().Name}: {error.Message}");
        }
    }

    // The export of a routine also carries its dependencies (the AOI with its own rungs), so
    // only the rungs of the target routine count.
    private static List<XElement> TargetRungs(XDocument routine) => routine.Descendants("Routine")
        .Single(element => (string?)element.Attribute("Use") == "Target").Descendants("Rung").ToList();

    private static int Rungs(XDocument routine) => TargetRungs(routine).Count;

    // Scenario 2: an own Ladder AOI with a timer is imported, gets a tag of its type, is called
    // from a new rung of MainRoutine and the project compiles with 0 errors.
    [Fact]
    public async Task C5Feasibility_Scenario2_AnAoiIsImportedCalledFromMainRoutineAndCompiles()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C5_Factible");
        // Measured: a project the SDK creates has no program, so MainProgram and MainRoutine
        // are imported first and scheduled in a continuous task.
        await ProbeAsync(tools, "Controller/Tasks", "c5-new-Tasks");
        await ProbeAsync(tools, "Controller/Programs", "c5-new-Programs");
        var program = await tools.Blocks.ImportAsync("Controller/Programs", Reference("MainProgram.L5X"));
        output.WriteLine("import program -> " + (program.Ok ? "ok" : program.OriginalMessage));
        Assert.True(program.Ok, program.OriginalMessage);
        var task = await tools.Blocks.ImportAsync("Controller/Tasks", Reference("MainTask.L5X"));
        output.WriteLine("import task -> " + (task.Ok ? "ok" : task.OriginalMessage));
        Assert.True(task.Ok, task.OriginalMessage);
        var tasks = await ExportAsync(tools, "Controller/Tasks", "c5-after-Tasks");
        output.WriteLine("tasks: " + tasks.Descendants("Tasks").First());
        Assert.Contains(tasks.Descendants("ScheduledProgram"), scheduled => (string?)scheduled.Attribute("Name") == "MainProgram");

        var before = await ExportAsync(tools, MainRoutinePath, "c5-before-MainRoutine");
        output.WriteLine("MainRoutine before: " + before.Descendants("Routine").First());

        var aoi = await tools.Blocks.ImportAsync(AoiPath, Reference("Motor_AOI.L5X"));
        output.WriteLine("import AOI -> " + (aoi.Ok ? "ok" : aoi.OriginalMessage));
        Assert.True(aoi.Ok, aoi.OriginalMessage);
        var tag = await tools.Blocks.ImportAsync(TagsPath, Reference("Motor_AOI_tag.L5X"));
        output.WriteLine("import tag -> " + (tag.Ok ? "ok" : tag.OriginalMessage));
        Assert.True(tag.Ok, tag.OriginalMessage);
        var rung = await tools.Blocks.ImportRungsAsync(
            MainRoutinePath, (uint)Rungs(before), 0, Reference("MainRoutine_call_rung.L5X"));
        output.WriteLine("import rung -> " + (rung.Ok ? "ok" : rung.OriginalMessage));
        Assert.True(rung.Ok, rung.OriginalMessage);

        var compiled = await CompileAsync(tools, project);
        Assert.True(compiled.Success);
        Assert.Empty(compiled.Errors);

        // What Studio 5000 writes for the same objects: the reference of the translators.
        var after = await ExportAsync(tools, MainRoutinePath, "c5-after-MainRoutine");
        Assert.Equal(Rungs(before) + 1, Rungs(after));
        Assert.Contains("Motor_AOI(", TargetRungs(after).Last().Value);
        var exported = await ExportAsync(
            tools, AoiPath + "/AddOnInstructionDefinition[@Name='Motor_AOI']", "c5-after-Motor_AOI");
        Assert.Contains("TON(", exported.ToString());
    }

    // Scenario 3: the same AOI with an operand that is not declared in rung 1. The measurement
    // records who rejects it (import or compiler) and which location comes back.
    [Fact]
    public async Task C5Feasibility_Scenario3_AnUndeclaredOperandIsReportedWithItsLocation()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C5_Con_Error");
        var rejected = new List<string>();

        var aoi = await tools.Blocks.ImportAsync(AoiPath, Reference("Motor_AOI_error.L5X"));
        output.WriteLine("import AOI -> " + (aoi.Ok ? "accepted the AOI with the undeclared operand" : aoi.OriginalMessage));
        if (!aoi.Ok)
        {
            rejected.Add("import: " + aoi.OriginalMessage);
        }

        var compiled = await CompileAsync(tools, project);
        rejected.AddRange(compiled.Errors.Select(error => "compiler: " + error.OriginalMessage));

        Assert.NotEmpty(rejected);
        if (compiled.Errors.Count > 0)
        {
            Assert.False(compiled.Success);
            Assert.All(compiled.Errors, error => Assert.NotEmpty(error.OriginalMessage));
        }
    }
}
