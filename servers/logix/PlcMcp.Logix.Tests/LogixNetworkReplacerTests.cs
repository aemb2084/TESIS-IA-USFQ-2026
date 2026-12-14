using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C4-REEMPLAZAR-RED: replace_network of mcp-logix against a simulated engine. The
/// AOI is the one the writer of the product produces; the routines are written for these tests.
/// </summary>
public sealed class LogixNetworkReplacerTests : IDisposable
{
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";
    private const string ProgramsPath = "Controller/Programs";
    private const string Call = "Motor_Retardo(Motor_Retardo_01,DI_000,DI_001,DO_000);";

    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _log = [];
    private readonly FakeEngine _engine = new();

    public LogixNetworkReplacerTests()
    {
        File.WriteAllText(_project, "x");
        _engine.Exports[AoisPath] = new L5xLadderWriter().Write(L5xLadderWriterTests.Fixture("temporizador")).Text!;
        _engine.Exports[ProgramsPath] = Programs(("MainProgram", "MainRoutine", new[] { "XIC(DI_000)OTE(DO_001);", Call }));
    }

    public void Dispose() => File.Delete(_project);

    private static string Programs(params (string Program, string Routine, string[] Rungs)[] routines) =>
        new XElement("RSLogix5000Content", new XElement("Controller", new XElement("Programs", new XAttribute("Use", "Target"),
            routines.GroupBy(routine => routine.Program).Select(program => new XElement("Program", new XAttribute("Name", program.Key),
                new XElement("Routines", program.Select(routine => new XElement("Routine", new XAttribute("Name", routine.Routine), new XAttribute("Type", "RLL"),
                    new XElement("RLLContent", routine.Rungs.Select((rung, number) =>
                        new XElement("Rung", new XAttribute("Number", number), new XElement("Text", rung))))))))))))
        .ToString();

    private sealed class FakeEngine : ILogixBlockEngine
    {
        public Dictionary<string, string> Exports { get; } = [];

        public List<string> Calls { get; } = [];

        public List<(string Path, uint Position, uint Replace, string File)> Rungs { get; } = [];

        public string? ImportFailure { get; set; }

        public Task EnsureOpenAsync(string acdPath)
        {
            Calls.Add("open");
            return Task.CompletedTask;
        }

        public Task SaveAsync()
        {
            Calls.Add("save");
            return Task.CompletedTask;
        }

        public Task<string> ExportAsync(string xPath) => Task.FromResult(Exports[xPath]);

        public Task<LogixImportResult> ImportAsync(string xPath, string l5x)
        {
            Calls.Add("import");
            return Task.FromResult(LogixImportResult.Success);
        }

        public Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x)
        {
            Calls.Add("rungs");
            Rungs.Add((routineXPath, position, replace, l5x));
            return Task.FromResult(ImportFailure == null ? LogixImportResult.Success : LogixImportResult.Failed(ImportFailure));
        }
    }

    private LogixNetworkReplacer Replacer(bool connects = true) => new(
        _engine,
        async open =>
        {
            if (connects)
            {
                await open();
            }
            return new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con Studio 5000.", connects ? "" : "timeout");
        },
        _log.Add);

    private ReplaceNetworkInput Input(string block, int index, LadderNetwork network, string? program = null) => new()
    {
        Platform = Platforms.Logix,
        ProjectPath = _project,
        BlockName = block,
        Program = program,
        Index = index,
        Network = network,
    };

    private static LadderNetwork Delay(int preset = 5000, string operand = "Enclavado")
    {
        var network = new LadderNetwork { Title = "Retardo con paro" };
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = operand });
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
        network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo", PresetMs = preset });
        return network;
    }

    private static LadderNetwork TagLogic(string output = LadderInstructions.Coil)
    {
        var network = new LadderNetwork { Title = "" };
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "DI_001" });
        network.Outputs.Add(new LadderOutput
        {
            Instruction = output,
            Operand = "DO_000",
            Instance = output == LadderInstructions.Ton ? "Retardo" : null,
            PresetMs = output == LadderInstructions.Ton ? 100 : null,
        });
        return network;
    }

    private static XElement Rung(string file) => XDocument.Parse(file).Descendants("Rung").Single();

    // Scenario 1: only the rung asked for is replaced, at its position.
    [Fact]
    public async Task Scenario1_GivenAnAoiOfThreeRungs_WhenTheSecondIsReplaced_ThenOneRungIsImportedAtItsPosition()
    {
        var block = L5xLadderWriterTests.Fixture("temporizador");
        var expected = L5xLadderWriter.RungText(Delay(), 2, new LadderSymbols(block));

        var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 1, Delay()));

        Assert.Empty(result.Errors);
        Assert.True(result.Replaced);
        Assert.Equal(1, result.Index);
        var sent = Assert.Single(_engine.Rungs);
        Assert.Equal((L5xCall.AoiRoutinePath("Motor_Retardo"), 1u, 1u), (sent.Path, sent.Position, sent.Replace));
        Assert.Equal(expected, Rung(sent.File).Element("Text")!.Value);
        Assert.Equal("Retardo con paro", Rung(sent.File).Element("Comment")!.Value);
        Assert.Equal(new[] { "open", "rungs", "save" }, _engine.Calls);
    }

    // Scenario 2: a rung of a routine, over tags; the call is not part of what is sent.
    [Fact]
    public async Task Scenario2_GivenARoutineWithACall_WhenTheLogicRungIsReplaced_ThenOnlyThatRungIsSent()
    {
        var result = await Replacer().ReplaceAsync(Input("MainRoutine", 0, TagLogic()));

        Assert.Empty(result.Errors);
        Assert.True(result.Replaced);
        var sent = Assert.Single(_engine.Rungs);
        Assert.Equal((L5xCall.RoutinePath("MainProgram", "MainRoutine"), 0u, 1u), (sent.Path, sent.Position, sent.Replace));
        Assert.Equal("XIO(DI_001)OTE(DO_000);", Rung(sent.File).Element("Text")!.Value);
        Assert.DoesNotContain("Motor_Retardo", sent.File);
    }

    // Scenario 4: an index that does not exist.
    [Theory]
    [InlineData("Motor_Retardo", 3, "0, 1, 2")]
    [InlineData("MainRoutine", 2, "0, 1")]
    public async Task Scenario4_GivenAnIndexOutsideTheBlock_ThenAStructuredErrorAndNothingIsImported(string block, int index, string existing)
    {
        var result = await Replacer().ReplaceAsync(Input(block, index, block == "MainRoutine" ? TagLogic() : Delay()));

        Assert.False(result.Replaced);
        var error = Assert.Single(result.Errors);
        Assert.Equal(block, error.Location.Block);
        Assert.Contains(existing, error.Message);
        Assert.Empty(_engine.Rungs);
    }

    // Measured: in Studio 5000 the preset of a timer is the value of its tag, not part of the rung.
    [Fact]
    public async Task GivenAnotherPresetForATimerOfTheAoi_ThenItIsRejectedAndTheEngineerIsToldToReplaceTheBlock()
    {
        var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 1, Delay(preset: 8000)));

        Assert.False(result.Replaced);
        var error = Assert.Single(result.Errors);
        Assert.Contains("Retardo", error.Message);
        Assert.Contains("import_block", error.Message);
        Assert.Empty(_engine.Rungs);
    }

    [Fact]
    public async Task GivenAnOperandTheAoiDoesNotDeclare_ThenTheErrorNamesItAndNothingIsImported()
    {
        var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 1, Delay(operand: "Emergencia")));

        Assert.False(result.Replaced);
        Assert.Contains("Emergencia", Assert.Single(result.Errors).Message);
        Assert.Empty(_engine.Rungs);
    }

    [Fact]
    public async Task GivenATimerInARungOfARoutine_ThenItIsRejectedBecauseTheRoutineHasNoVariablesOfItsOwn()
    {
        var result = await Replacer().ReplaceAsync(Input("MainRoutine", 0, TagLogic(LadderInstructions.Ton)));

        Assert.False(result.Replaced);
        Assert.Contains("TON", Assert.Single(result.Errors).Message);
        Assert.Empty(_engine.Rungs);
    }

    [Fact]
    public async Task GivenABlockThatIsMissingOrARoutineOfTwoPrograms_ThenTheErrorSaysWhatToName()
    {
        var missing = await Replacer().ReplaceAsync(Input("No_Existe", 0, TagLogic()));
        Assert.Contains("Motor_Retardo", Assert.Single(missing.Errors).Message);
        Assert.Contains("MainRoutine", missing.Errors[0].Message);

        _engine.Exports[ProgramsPath] = Programs(
            ("MainProgram", "MainRoutine", new[] { "NOP();" }), ("Otro", "MainRoutine", new[] { "NOP();", "NOP();" }));
        var ambiguous = await Replacer().ReplaceAsync(Input("MainRoutine", 0, TagLogic()));
        Assert.Contains("Otro", Assert.Single(ambiguous.Errors).Message);
        Assert.Empty(_engine.Rungs);

        var named = await Replacer().ReplaceAsync(Input("MainRoutine", 1, TagLogic(), program: "Otro"));
        Assert.True(named.Replaced);
        Assert.Equal(L5xCall.RoutinePath("Otro", "MainRoutine"), Assert.Single(_engine.Rungs).Path);
    }

    [Fact]
    public async Task GivenAnotherPlatformAMissingProjectOrNoSession_ThenItIsAnErrorBeforeTouchingStudio5000()
    {
        var other = Input("Motor_Retardo", 1, Delay());
        other.Platform = Platforms.Tia;
        Assert.Contains("tia", Assert.Single((await Replacer().ReplaceAsync(other)).Errors).Message);

        var missing = Input("Motor_Retardo", 1, Delay());
        missing.ProjectPath = Path.Combine(Path.GetTempPath(), "no-existe.ACD");
        Assert.Contains("no-existe.ACD", Assert.Single((await Replacer().ReplaceAsync(missing)).Errors).Message);

        var closed = await Replacer(connects: false).ReplaceAsync(Input("Motor_Retardo", 1, Delay()));
        Assert.Contains("sesión", Assert.Single(closed.Errors).Message);
        Assert.Empty(_engine.Calls);
    }

    [Fact]
    public async Task GivenStudio5000RejectsTheRung_ThenTheErrorKeepsTheOriginalTextAndNothingIsSaved()
    {
        _engine.ImportFailure = "RxCMP_E_OPERAND_TAGNOTFOUND - Tag not found.";

        var result = await Replacer().ReplaceAsync(Input("MainRoutine", 0, TagLogic()));

        Assert.False(result.Replaced);
        var error = Assert.Single(result.Errors);
        Assert.Contains("Studio 5000", error.Message);
        Assert.Contains("RxCMP_E_OPERAND_TAGNOTFOUND", error.OriginalMessage);
        Assert.DoesNotContain("save", _engine.Calls);
    }

    [Fact]
    public void TheToolIsPublishedWithTheContractOfTheSchemas()
    {
        Assert.Contains("\"index\"", ContractSchemas.ToolInput("replace_network").GetRawText());
        Assert.Contains("replace_network", LogixNetworkReplacer.Description);
        Assert.Contains("Studio 5000", LogixNetworkReplacer.Description);
    }
}
