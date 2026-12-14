using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit.Abstractions;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-FACTIBILIDAD, platform: measures with Studio 5000 V38 what the Logix Designer SDK
/// returns for the controller, the modules, the tags, the programs, the routines and the AOIs of a
/// project, and in which form the logic comes. The project made by hand in the editor is read
/// from the path of <c>PLC_C2_LOGIX_PROJECT</c>, always through a copy; without the variable that
/// measurement is omitted with a notice. Run by hand:
/// <c>dotnet test servers/logix/PlcMcp.Logix.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2Feasibility"</c>.
/// </summary>
[Trait("Category", "Platform")]
public partial class LogixC2FeasibilityTests(ITestOutputHelper output)
{
    /// <summary>Path of the .ACD the author made by hand in the editor.</summary>
    public const string HandmadeVariable = "PLC_C2_LOGIX_PROJECT";

    private static readonly string[] Probes =
    [
        "Controller", "Controller/Modules", "Controller/Tags", "Controller/Tasks", "Controller/Programs",
        "Controller/AddOnInstructionDefinitions", "Controller/DataTypes",
    ];

    // The mnemonics L5xLadderWriter (C5) emits: anything else is new to the reader.
    private static readonly HashSet<string> WriterMnemonics = new(StringComparer.Ordinal)
    {
        "XIC", "XIO", "ONS", "OTE", "OTL", "OTU", "TON", "TOF", "CTU", "CTD", "EQ", "NE", "GT", "GE", "LT", "LE",
        "ADD", "SUB", "MUL", "DIV", "MOVE", "NOP",
    };

    private static string Reference(string file) => File.ReadAllText(Path.Combine(
        LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", file));

    private static string Hash(string file) =>
        Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))) + "|" + File.GetLastWriteTimeUtc(file).Ticks;

    private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
    {
        using var arguments = JsonDocument.Parse(ContractJson.Serialize(input));
        var json = await call(arguments.RootElement);
        output.WriteLine($"{tool} -> {(json.Length > 900 ? json[..900] + "…" : json)}");
        return ContractJson.Deserialize<TResult>(json);
    }

    private async Task<string> CreateProjectAsync(LogixTools tools, string name)
    {
        Directory.CreateDirectory(LogixPlatformTests.Work);
        var input = LogixPlatformTests.FixtureInput();
        input.ProjectModel.ProjectName = name;
        input.WorkDir = LogixPlatformTests.Work;
        var created = await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input);
        Assert.Empty(created.Errors);
        return created.ProjectPath!;
    }

    private async Task ImportAsync(LogixTools tools, string xPath, string file)
    {
        var imported = await tools.Blocks.ImportAsync(xPath, Reference(file));
        output.WriteLine($"import {file} -> " + (imported.Ok ? "ok" : imported.OriginalMessage));
        Assert.True(imported.Ok, imported.OriginalMessage);
    }

    /// <summary>Exports an XPath and keeps the file in the work folder; null when the SDK refuses.</summary>
    private async Task<XDocument?> TryExportAsync(LogixTools tools, string xPath, string label)
    {
        try
        {
            var text = await tools.Blocks.ExportAsync(xPath);
            var file = Path.Combine(LogixPlatformTests.Work, $"{label}-{xPath.Replace('/', '_').Replace('\'', '_')}.L5X");
            await File.WriteAllTextAsync(file, text);
            output.WriteLine($"export {xPath} -> {file} ({text.Length} chars)");
            return XDocument.Parse(text);
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            output.WriteLine($"export {xPath} REFUSED -> {error.GetType().Name}: {error.Message}");
            return null;
        }
    }

    private static string Attributes(XElement element, params string[] names) =>
        string.Join(" ", names.Select(name => $"{name}={(string?)element.Attribute(name)}"));

    /// <summary>Prints every structural element an export holds, one line each.</summary>
    private void Report(XDocument document)
    {
        var root = document.Root!;
        output.WriteLine("  root: " + Attributes(root, "TargetType", "TargetName", "SoftwareRevision", "ContainsContext"));
        foreach (var controller in root.Elements("Controller"))
        {
            output.WriteLine("  controller: " + Attributes(controller, "Use", "Name", "ProcessorType", "MajorRev", "MinorRev"));
        }
        foreach (var module in root.Descendants("Module"))
        {
            var ports = module.Descendants("Port").Select(port => Attributes(port, "Id", "Address", "Type", "Upstream"));
            output.WriteLine("  module: " + Attributes(module, "Name", "CatalogNumber", "ParentModule", "Major") + " | ports: " + string.Join(" ; ", ports));
        }
        foreach (var tag in root.Descendants("Tag"))
        {
            var scope = tag.Ancestors("Program").Select(program => (string?)program.Attribute("Name")).FirstOrDefault() ?? "controller";
            output.WriteLine($"  tag [{scope}]: " + Attributes(tag, "Name", "TagType", "DataType", "AliasFor", "Dimensions", "Usage"));
        }
        foreach (var type in root.Descendants("DataType"))
        {
            output.WriteLine("  data type: " + Attributes(type, "Name", "Family", "Class") + " | members: "
                + string.Join(", ", type.Descendants("Member").Select(member => $"{(string?)member.Attribute("Name")}:{(string?)member.Attribute("DataType")}")));
        }
        foreach (var task in root.Descendants("Task"))
        {
            output.WriteLine("  task: " + Attributes(task, "Name", "Type") + " | programs: "
                + string.Join(", ", task.Descendants("ScheduledProgram").Select(program => (string?)program.Attribute("Name"))));
        }
        foreach (var aoi in root.Descendants("AddOnInstructionDefinition"))
        {
            output.WriteLine("  aoi: " + Attributes(aoi, "Name", "Revision"));
            foreach (var parameter in aoi.Descendants("Parameter"))
            {
                output.WriteLine("    parameter: " + Attributes(parameter, "Name", "DataType", "Usage", "Required", "Visible"));
            }
            foreach (var local in aoi.Descendants("LocalTag"))
            {
                output.WriteLine("    local tag: " + Attributes(local, "Name", "DataType"));
            }
        }
        foreach (var routine in root.Descendants("Routine"))
        {
            var owner = routine.Ancestors().Select(parent => parent.Name.LocalName + ":" + (string?)parent.Attribute("Name"))
                .FirstOrDefault(parent => parent.StartsWith("Program:", StringComparison.Ordinal) || parent.StartsWith("AddOnInstructionDefinition:", StringComparison.Ordinal));
            output.WriteLine($"  routine [{owner}]: " + Attributes(routine, "Name", "Type", "Use")
                + " | content: " + string.Join(", ", routine.Elements().Select(element => element.Name.LocalName)));
            foreach (var rung in routine.Descendants("Rung"))
            {
                var text = rung.Element("Text")?.Value ?? "";
                var mnemonics = MnemonicPattern().Matches(text).Select(match => match.Groups[1].Value).ToList();
                var unknown = mnemonics.Where(mnemonic => !WriterMnemonics.Contains(mnemonic)).Distinct().ToList();
                output.WriteLine($"    rung {(string?)rung.Attribute("Number")} [{(string?)rung.Attribute("Type")}]: {text}");
                output.WriteLine("      mnemonics the C5 writer never emits: " + (unknown.Count == 0 ? "none" : string.Join(", ", unknown))
                    + $" | branch depth: {MaxDepth(text)}");
            }
            foreach (var line in routine.Descendants("Line"))
            {
                output.WriteLine($"    line {(string?)line.Attribute("Number")}: {line.Value}");
            }
        }
    }

    private static int MaxDepth(string rung)
    {
        var depth = 0;
        var max = 0;
        foreach (var character in rung)
        {
            depth += character == '[' ? 1 : character == ']' ? -1 : 0;
            max = Math.Max(max, depth);
        }
        return max;
    }

    // Scenario 1: the structure of a project create_project made is read back through the SDK:
    // controller, modules with their slot, tags and, after an AOI is imported, its interface.
    [Fact]
    public async Task C2Feasibility_Scenario1_TheStructureOfACreatedProjectIsReadBack()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        await CreateProjectAsync(tools, "C2_Estructura");
        await ImportAsync(tools, "Controller/Programs", "MainProgram.L5X");
        await ImportAsync(tools, "Controller/Tasks", "MainTask.L5X");
        await ImportAsync(tools, "Controller/AddOnInstructionDefinitions", "Motor_AOI.L5X");
        await ImportAsync(tools, "Controller/Tags", "Motor_AOI_tag.L5X");

        var exports = new Dictionary<string, XDocument?>();
        foreach (var probe in Probes)
        {
            exports[probe] = await TryExportAsync(tools, probe, "c2-estructura");
            if (exports[probe] != null)
            {
                Report(exports[probe]!);
            }
        }

        var modules = exports["Controller/Modules"];
        Assert.NotNull(modules);
        foreach (var catalog in new[] { "1756-L85E", "1756-IB16D", "1756-OB16D", "1756-IF6I", "1756-OF6CI" })
        {
            Assert.Contains(modules!.Descendants("Module"), module => (string?)module.Attribute("CatalogNumber") == catalog);
        }
        var tags = exports["Controller/Tags"];
        Assert.NotNull(tags);
        foreach (var tag in new[] { "DI_000", "DI_001", "DO_000", "AI_000", "AO_000" })
        {
            Assert.Contains(tags!.Descendants("Tag"), element => (string?)element.Attribute("Name") == tag);
        }
        var aois = exports["Controller/AddOnInstructionDefinitions"];
        Assert.NotNull(aois);
        Assert.Equal(
            ["Arranque", "Paro", "Motor"],
            aois!.Descendants("Parameter").Select(parameter => (string)parameter.Attribute("Name")!)
                .Where(name => name is not ("EnableIn" or "EnableOut")));
    }

    // Scenarios 2 and 3 with the project the author made by hand in the editor: everything is
    // exported from a copy and the forms the C5 writer never emits are listed.
    [Fact]
    public async Task C2Feasibility_Scenario2_3_TheHandmadeProjectIsExportedFromACopy()
    {
        var source = Environment.GetEnvironmentVariable(HandmadeVariable);
        if (string.IsNullOrEmpty(source) || !File.Exists(source))
        {
            output.WriteLine($"OMITTED: {HandmadeVariable} does not point to a project. The handmade forms were not measured.");
            return;
        }
        var before = Hash(source);
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);

        var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
            new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = Path.Combine(LogixPlatformTests.Work, "hecho-a-mano") });
        output.WriteLine("open_project_copy errors: " + string.Join(" | ", opened.Errors.Select(error => error.Message + " «" + error.OriginalMessage + "»")));
        Assert.True(opened.Opened);

        var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync,
            new CompileProjectInput { ProjectPath = opened.ProjectPath! });
        output.WriteLine($"the copy compiles: {compiled.Success}, errors {compiled.Errors.Count}");

        var routines = 0;
        foreach (var probe in Probes)
        {
            var exported = await TryExportAsync(tools, probe, "hecho-a-mano");
            if (exported != null)
            {
                Report(exported);
                routines += probe == "Controller/Programs" ? exported.Descendants("Routine").Count() : 0;
            }
        }

        Assert.True(routines > 0);
        Assert.Equal(before, Hash(source));
    }

    // Scenario 3 without the editor: an own routine in structured text is imported and exported,
    // to see what the SDK returns for a routine that is not Ladder.
    [Fact]
    public async Task C2Feasibility_Scenario3_AStructuredTextRoutineIsExportedAsLines()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C2_ST");
        await ImportAsync(tools, "Controller/Programs", "MainProgram_ST.L5X");
        await ImportAsync(tools, "Controller/Tasks", "MainTask.L5X");
        var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
        output.WriteLine($"the project with the ST routine compiles: {compiled.Success}");

        var exported = await TryExportAsync(
            tools, "Controller/Programs/Program[@Name='MainProgram']/Routines/Routine[@Name='Escalar_ST']", "c2-st");

        Assert.NotNull(exported);
        Report(exported!);
        var routine = exported!.Descendants("Routine").Single(element => (string?)element.Attribute("Name") == "Escalar_ST");
        Assert.Equal("ST", (string?)routine.Attribute("Type"));
        Assert.Contains(routine.Descendants("Line"), line => line.Value.Contains("END_IF"));
    }

    // What a project that does not compile gives: whether its structure and the AOI with the
    // error can still be exported.
    [Fact]
    public async Task C2Feasibility_AProjectThatDoesNotCompileIsMeasured()
    {
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        var project = await CreateProjectAsync(tools, "C2_No_Compila");
        var aoi = await tools.Blocks.ImportAsync("Controller/AddOnInstructionDefinitions", Reference("Motor_AOI_error.L5X"));
        output.WriteLine("import of the AOI with the error -> " + (aoi.Ok ? "accepted" : aoi.OriginalMessage));
        var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
        Assert.False(compiled.Success);

        var broken = await TryExportAsync(tools, "Controller/AddOnInstructionDefinitions", "c2-no-compila");
        var modules = await TryExportAsync(tools, "Controller/Modules", "c2-no-compila");
        output.WriteLine($"with compiler errors: export of the AOI with the error {(broken == null ? "refused" : "works")}, "
            + $"export of the modules {(modules == null ? "refused" : "works")}");
        if (broken != null)
        {
            Report(broken);
        }
        Assert.NotNull(modules);
    }

    [GeneratedRegex(@"([A-Za-z_][A-Za-z0-9_]*)\(")]
    private static partial Regex MnemonicPattern();
}
