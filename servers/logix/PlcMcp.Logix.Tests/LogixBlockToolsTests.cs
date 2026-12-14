using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-IMPORTAR-BLOQUE: import_block, list_blocks and add_block_call of mcp-logix
/// against a simulated engine that keeps a small project as XML written for these tests.
/// </summary>
public sealed class LogixBlockToolsTests : IDisposable
{
    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _log = [];
    private readonly FakeEngine _engine = new();

    public LogixBlockToolsTests() => File.WriteAllText(_project, "x");

    public void Dispose() => File.Delete(_project);

    /// <summary>A project as one XML tree: imports merge into it, exports read from it.</summary>
    private sealed class FakeEngine : ILogixBlockEngine
    {
        public XElement Controller { get; } = new("Controller",
            new XElement("AddOnInstructionDefinitions"), new XElement("Tags"), new XElement("Programs"), new XElement("Tasks"));

        public List<string> Calls { get; } = [];

        public string? ImportFailure { get; set; }

        public string? Opened { get; private set; }

        public string? OpenFailure { get; set; }

        public Task EnsureOpenAsync(string acdPath)
        {
            if (OpenFailure != null)
            {
                throw new InvalidOperationException(OpenFailure);
            }
            Opened = acdPath;
            return Task.CompletedTask;
        }

        public Task SaveAsync()
        {
            Calls.Add("save");
            return Task.CompletedTask;
        }

        public Task<string> ExportAsync(string xPath)
        {
            // Only the collections these tools read: Controller/<Collection>.
            var collection = Controller.Element(xPath.Split('/')[1])!;
            return Task.FromResult(new XElement("RSLogix5000Content", new XElement("Controller", new XElement(collection))).ToString());
        }

        public Task<LogixImportResult> ImportAsync(string xPath, string l5x)
        {
            if (ImportFailure != null)
            {
                return Task.FromResult(LogixImportResult.Failed(ImportFailure));
            }
            var collection = xPath.Split('/')[1];
            foreach (var item in XDocument.Parse(l5x).Root!.Element("Controller")!.Element(collection)!.Elements())
            {
                var name = (string?)item.Attribute("Name");
                Calls.Add($"import:{collection}:{name}");
                Controller.Element(collection)!.Elements().Where(existing => (string?)existing.Attribute("Name") == name).Remove();
                var copy = new XElement(item);
                copy.Attribute("Use")?.Remove();
                Controller.Element(collection)!.Add(copy);
            }
            return Task.FromResult(LogixImportResult.Success);
        }

        public Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x)
        {
            Calls.Add($"rungs:{routineXPath}:{position}:{replace}");
            var routine = Controller.Descendants("Routine").Single(candidate => routineXPath.Contains($"Routine[@Name='{(string?)candidate.Attribute("Name")}']"));
            foreach (var rung in XDocument.Parse(l5x).Descendants("Rung"))
            {
                routine.Element("RLLContent")!.Add(new XElement("Rung", new XAttribute("Number", position), new XElement("Text", rung.Element("Text")!.Value)));
            }
            return Task.FromResult(LogixImportResult.Success);
        }

        public List<string> Rungs(string routine) => Controller.Descendants("Routine")
            .Single(candidate => (string?)candidate.Attribute("Name") == routine)
            .Descendants("Rung").Select(rung => rung.Element("Text")!.Value).ToList();

        public void AddProgram(string program, string routine, params string[] rungs) =>
            Controller.Element("Programs")!.Add(new XElement("Program", new XAttribute("Name", program),
                new XElement("Routines", new XElement("Routine", new XAttribute("Name", routine), new XAttribute("Type", "RLL"),
                    new XElement("RLLContent", rungs.Select((text, index) => new XElement("Rung", new XAttribute("Number", index), new XElement("Text", text))))))));
    }

    private LogixBlockTools Tools(bool connects = true) =>
        new(
            _engine,
            async open =>
            {
                if (!connects)
                {
                    return new SessionOpenResult(false, 3, "No se pudo abrir la sesión con Studio 5000.");
                }
                await open();
                return new SessionOpenResult(true, 1, "");
            },
            _log.Add);

    private ImportBlockInput Import(string fixture = "temporizador", bool overwrite = false) => new()
    {
        Platform = Platforms.Logix,
        ProjectPath = _project,
        Block = L5xLadderWriterTests.Fixture(fixture),
        Overwrite = overwrite,
    };

    private AddBlockCallInput Call(params (string Parameter, string Operand)[] arguments) => new()
    {
        Platform = Platforms.Logix,
        ProjectPath = _project,
        TargetBlock = "MainRoutine",
        BlockName = "Motor_Retardo",
        InstanceName = "Motor_Retardo_01",
        Arguments = arguments.Select(argument => new BlockArgument { Parameter = argument.Parameter, Operand = argument.Operand }).ToList(),
    };

    private static (string, string)[] DefaultArguments() => [("Arranque", "DI_000"), ("Paro", "DI_001"), ("Motor", "DO_000")];

    // ---------------------------------------------------------------- open_project_copy (C5 on an existing project)

    private OpenProjectCopyInput ExistingProject(out string source, out string work)
    {
        var root = Path.Combine(Path.GetTempPath(), "plcmcp-existing-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "planta"));
        source = Path.Combine(root, "planta", "Linea_3.ACD");
        File.WriteAllText(source, "proyecto del ingeniero");
        work = Path.Combine(root, "trabajo");
        return new OpenProjectCopyInput { Platform = Platforms.Logix, SourcePath = source, WorkDir = work };
    }

    [Fact]
    public async Task OpenCopy_Scenario1_TheCopyIsOpenedAndTheOriginalIsNeverTouched()
    {
        var input = ExistingProject(out var source, out var work);
        var stamp = File.GetLastWriteTimeUtc(source);
        _engine.AddProgram("MainProgram", "MainRoutine", "NOP();");
        _engine.Controller.Add(new XElement("Modules", new XElement("Module", new XAttribute("Name", "Local"), new XAttribute("CatalogNumber", "1756-L85E"))));

        var result = await Tools().OpenCopyAsync(input);

        Assert.Empty(result.Errors);
        Assert.True(result.Opened);
        Assert.StartsWith(work, result.ProjectPath);
        Assert.EndsWith(".ACD", result.ProjectPath);
        Assert.Equal("1756-L85E", result.Controller);
        Assert.Equal(["MainProgram:program", "MainRoutine:routine"], result.Blocks.Select(block => $"{block.Name}:{block.Kind}"));
        // Studio 5000 was only ever given the copy.
        Assert.Equal(result.ProjectPath, _engine.Opened);
        Assert.Equal("proyecto del ingeniero", File.ReadAllText(source));
        Assert.Equal(stamp, File.GetLastWriteTimeUtc(source));
        Directory.Delete(Path.GetDirectoryName(work)!, true);
    }

    [Fact]
    public async Task OpenCopy_Scenario3_AProjectThatCannotBeOpenedLeavesNoCopyAndTellsTheEngineer()
    {
        var input = ExistingProject(out var source, out var work);
        _engine.OpenFailure = "The project was created with a newer version of Logix Designer.";

        var result = await Tools().OpenCopyAsync(input);

        Assert.False(result.Opened);
        Assert.Null(result.ProjectPath);
        var error = Assert.Single(result.Errors);
        Assert.Contains("newer version", error.OriginalMessage);
        Assert.False(Directory.Exists(work) && Directory.EnumerateFileSystemEntries(work).Any());
        Assert.True(File.Exists(source));
        Directory.Delete(Path.GetDirectoryName(work)!, true);
    }

    // ---------------------------------------------------------------- import_block

    [Fact]
    public async Task Import_Scenario1_TheBlockIsTranslatedImportedAndSaved()
    {
        var result = await Tools().ImportAsync(Import());

        Assert.Empty(result.Errors);
        Assert.True(result.Imported);
        Assert.Equal("Motor_Retardo", result.BlockName);
        Assert.Equal(["block:Motor_Retardo"], result.Created);
        Assert.Equal(_project, _engine.Opened);
        Assert.Equal(["import:AddOnInstructionDefinitions:Motor_Retardo", "save"], _engine.Calls);
    }

    [Fact]
    public async Task Import_Scenario3_AnExistingAoiIsNotReplacedWithoutOverwrite()
    {
        await Tools().ImportAsync(Import());
        _engine.Calls.Clear();

        var result = await Tools().ImportAsync(Import());

        Assert.False(result.Imported);
        var error = Assert.Single(result.Errors);
        Assert.Equal("Motor_Retardo", error.Location.Block);
        Assert.Contains("ya existe", error.Message);
        Assert.Empty(_engine.Calls);

        Assert.True((await Tools().ImportAsync(Import(overwrite: true))).Imported);
    }

    [Fact]
    public async Task Import_WhenStudio5000RejectsTheFileTheManufacturerMessageComesBack()
    {
        _engine.ImportFailure = "RxIMPORT_E_SOMETHING - The import failed.";

        var result = await Tools().ImportAsync(Import());

        Assert.False(result.Imported);
        var error = Assert.Single(result.Errors);
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.Contains("RxIMPORT_E_SOMETHING", error.OriginalMessage);
        Assert.DoesNotContain("save", _engine.Calls);
    }

    [Fact]
    public async Task Import_ABlockTheTranslatorCannotWriteOrOfAnotherPlatformIsNotSent()
    {
        var input = Import();
        input.Block.Networks[0].Outputs[0].Instruction = "JMP";
        Assert.Equal(1, Assert.Single((await Tools().ImportAsync(input)).Errors).Location.Network);

        var other = Import();
        other.Platform = Platforms.Tia;
        Assert.Contains("tia", Assert.Single((await Tools().ImportAsync(other)).Errors).Message);

        var missing = Import();
        missing.ProjectPath = _project + ".no";
        Assert.Contains("No existe", Assert.Single((await Tools().ImportAsync(missing)).Errors).Message);
        Assert.Empty(_engine.Calls);
    }

    [Fact]
    public async Task Import_WithoutSessionNothingIsDone()
    {
        var result = await Tools(connects: false).ImportAsync(Import());

        Assert.False(result.Imported);
        Assert.Contains("sesión", Assert.Single(result.Errors).Message);
        Assert.Empty(_engine.Calls);
    }

    // ---------------------------------------------------------------- list_blocks

    [Fact]
    public async Task List_ProgramsRoutinesAndAoisOfTheProject()
    {
        _engine.AddProgram("MainProgram", "MainRoutine", "NOP();");
        await Tools().ImportAsync(Import());

        var result = await Tools().ListAsync(new ListBlocksInput { Platform = Platforms.Logix, ProjectPath = _project });

        Assert.Empty(result.Errors);
        Assert.Equal(
            ["MainProgram:program:", "MainRoutine:routine:RLL", "Motor_Retardo:aoi:RLL"],
            result.Blocks.Select(block => $"{block.Name}:{block.Kind}:{block.Language}"));
    }

    // ---------------------------------------------------------------- add_block_call

    [Fact]
    public async Task Call_Scenario1_TheTagIsCreatedAndTheCallIsTheLastRung()
    {
        _engine.AddProgram("MainProgram", "MainRoutine", "XIC(DI_000)OTE(DO_001);");
        await Tools().ImportAsync(Import());
        _engine.Calls.Clear();

        var result = await Tools().AddCallAsync(Call(DefaultArguments()));

        Assert.Empty(result.Errors);
        Assert.True(result.Added);
        Assert.Equal(1, result.Network);
        Assert.Equal(["instance:Motor_Retardo_01"], result.Created);
        // Scenario 4: the rung that was there is untouched; the call is inserted after it, replacing none.
        Assert.Equal(["XIC(DI_000)OTE(DO_001);", "Motor_Retardo(Motor_Retardo_01,DI_000,DI_001,DO_000);"], _engine.Rungs("MainRoutine"));
        Assert.Contains("rungs:Controller/Programs/Program[@Name='MainProgram']/Routines/Routine[@Name='MainRoutine']:1:0", _engine.Calls);
        Assert.Equal("Motor_Retardo", (string?)_engine.Controller.Element("Tags")!.Elements("Tag").Single().Attribute("DataType"));
        Assert.Equal("save", _engine.Calls.Last());
    }

    [Fact]
    public async Task Call_AProjectWithoutProgramGetsMainProgramMainRoutineAndItsTask()
    {
        await Tools().ImportAsync(Import());

        var result = await Tools().AddCallAsync(Call(DefaultArguments()));

        Assert.True(result.Added);
        Assert.Equal(["task:MainTask", "program:MainProgram", "routine:MainRoutine", "instance:Motor_Retardo_01"], result.Created);
        Assert.Equal("MainProgram", (string?)_engine.Controller.Element("Tasks")!.Descendants("ScheduledProgram").Single().Attribute("Name"));
        // Measured: a routine cannot be imported empty, so it starts with a NOP rung.
        Assert.Equal(["NOP();", "Motor_Retardo(Motor_Retardo_01,DI_000,DI_001,DO_000);"], _engine.Rungs("MainRoutine"));
        Assert.Equal(1, result.Network);
    }

    [Fact]
    public async Task Call_TheArgumentsFollowTheOrderOfTheParametersNotOfTheRequest()
    {
        _engine.AddProgram("MainProgram", "MainRoutine");
        await Tools().ImportAsync(Import());

        await Tools().AddCallAsync(Call(("Motor", "DO_000"), ("Paro", "DI_001"), ("Arranque", "DI_000")));

        Assert.Equal(["Motor_Retardo(Motor_Retardo_01,DI_000,DI_001,DO_000);"], _engine.Rungs("MainRoutine"));
    }

    [Fact]
    public async Task Call_AnInstanceTagThatExistsIsReused()
    {
        _engine.AddProgram("MainProgram", "MainRoutine");
        await Tools().ImportAsync(Import());
        _engine.Controller.Element("Tags")!.Add(new XElement("Tag", new XAttribute("Name", "Motor_Retardo_01"), new XAttribute("DataType", "Motor_Retardo")));

        var result = await Tools().AddCallAsync(Call(DefaultArguments()));

        Assert.True(result.Added);
        Assert.Empty(result.Created);
    }

    [Fact]
    public async Task Call_AMissingArgumentOrAnUnknownParameterIsAnErrorAndNothingChanges()
    {
        _engine.AddProgram("MainProgram", "MainRoutine");
        await Tools().ImportAsync(Import());
        _engine.Calls.Clear();

        // In Studio 5000 every parameter of the AOI is an operand of the call: none can be left out.
        var missing = await Tools().AddCallAsync(Call(("Arranque", "DI_000"), ("Motor", "DO_000")));
        Assert.False(missing.Added);
        Assert.Contains("Paro", Assert.Single(missing.Errors).Message);

        var unknown = await Tools().AddCallAsync(Call(("Arranque", "DI_000"), ("Paro", "DI_001"), ("Motor", "DO_000"), ("Velocidad", "AI_000")));
        Assert.False(unknown.Added);
        Assert.Contains("Velocidad", Assert.Single(unknown.Errors).Message);
        Assert.Empty(_engine.Calls);
        Assert.Empty(_engine.Rungs("MainRoutine"));
    }

    [Fact]
    public async Task Call_AnAoiOrARoutineThatDoesNotExistIsAnError()
    {
        _engine.AddProgram("MainProgram", "MainRoutine");
        Assert.Contains("Motor_Retardo", Assert.Single((await Tools().AddCallAsync(Call(DefaultArguments()))).Errors).Message);

        await Tools().ImportAsync(Import());
        var input = Call(DefaultArguments());
        input.TargetBlock = "Otra";
        var result = await Tools().AddCallAsync(input);
        Assert.False(result.Added);
        Assert.Contains("Otra", Assert.Single(result.Errors).Message);
    }
}
